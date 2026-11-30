#!/usr/bin/env python3
"""
Histórico FICTÍCIO para a apresentação dos níveis tático e estratégico.

Os painéis tático e estratégico leem só os resumos (resumo_atributo e
resumo_status). Como a coleta real ainda é curta, este script inventa um
histórico desde 01/01/2022 até a hora atual, com o comportamento medido nas
leituras reais da API (ritmos, faixas de valores, status), para os gráficos
terem o que mostrar. A "história" que os dados contam está em
docs/dados-ficticios.md.

Como entra no banco (sem mudar estrutura nenhuma):
  * resumos por HORA nos últimos 89 dias e por DIA antes disso, no mesmo
    formato que a síntese do backend grava;
  * semana, mês e ano são recalculados pelo próprio backend a partir deles
    (o script reabre a síntese em sintese_controle; leva até 1 minuto com o
    backend no ar, ou acontece quando ele iniciar);
  * só preenche horas e dias SEM dados: o que foi coletado de verdade fica;
  * antes de gravar, guarda os resumos reais em
    database/04_dados_ficticios.backup.sql (fora do Git), que o "remover" usa.

Uso (MySQL no ar; o backend pode estar rodando):
    python3 database/04_dados_ficticios.py              insere ou completa até a hora atual
    python3 database/04_dados_ficticios.py --simular    só mostra os números, não grava nada
    python3 database/04_dados_ficticios.py remover      apaga o fictício e devolve o real

Requer Python 3.8+ e o cliente "mysql" no PATH. A conexão é a mesma do backend
(backend/Pi3.Backend/appsettings.Local.json ou ConnectionStrings__Banco).
"""

from __future__ import annotations

import argparse
import bisect
import heapq
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PASTA_BACKEND = RAIZ / 'backend' / 'Pi3.Backend'
ARQUIVO_BACKUP = Path(__file__).resolve().parent / '04_dados_ficticios.backup.sql'

HORA, DIA = 3600, 86400
G_HORA, G_DIA = 1, 2
LEITURA_S = 4.93          # intervalo médio entre leituras da API (medido em 10/11 e 27/11/2026)
LINHAS_POR_INSERT = 2000
AMBIENTE = 24.0           # °C dentro do galpão, na média do ano
ESFRIAR_S = 2 * HORA      # constante de tempo do resfriamento de uma máquina parada
OPERA = ('OPERANDO', 'ATENCAO')
FORA = 'FORA'              # planta desligada: nenhuma leitura


# ---------------------------------------------------------------------------
# Comportamento das máquinas. Médias e desvios das leituras reais operando;
# efeitos de desgaste, clima e carga seguem o simulador (backend/Pi3.Simulador).
# ---------------------------------------------------------------------------

class Medida:
    def __init__(self, media, ruido, desgaste=0.0, clima=0.0, lenta=0.0, parada=None, queda=0.0,
                 ruido_parada=0.0, casas=4, piso=0.0, teto=math.inf, atencao=0.0):
        self.media = media              # média operando, com desgaste e clima na média
        self.ruido = ruido              # desvio padrão dentro de um trecho
        self.desgaste = desgaste        # por unidade de desgaste acima da média
        self.clima = clima              # por °C de variação da temperatura ambiente
        self.lenta = lenta              # por unidade da variável lenta (carga da esteira)
        self.parada = parada            # valor com a máquina parada (None: média - queda)
        self.queda = queda
        self.ruido_parada = ruido_parada
        self.casas = casas
        self.piso = piso
        self.teto = teto
        self.atencao = atencao          # acréscimo durante o status ATENCAO


class Lenta:
    """Variável que muda devagar (carga da esteira, velocidade da embaladora): média por hora em AR(1)."""

    def __init__(self, atributo, media, desvio_hora, desvio_interno, minimo, maximo, persistencia, casas):
        self.atributo, self.media, self.desvio_hora = atributo, media, desvio_hora
        self.desvio_interno, self.minimo, self.maximo = desvio_interno, minimo, maximo
        self.persistencia, self.casas = persistencia, casas


MODELOS = {
    'TORNO_CNC': dict(
        medidas={
            'temperatura': Medida(57.5, 0.9, desgaste=0.03, clima=0.5, queda=8.0, atencao=2.5),
            'vibracao': Medida(2.0, 0.06, desgaste=0.004, parada=0.025, ruido_parada=0.015, casas=5, atencao=0.3),
            'rotacao': Medida(3096, 1.5, desgaste=-0.6, parada=0.0, casas=0),
        },
        producao=('producao', 18.0, 0.0),   # contador, peças por leitura, ruído por leitura
        perdas=('defeitos', 0.0020),        # perdas por peça em 2026
        desgaste=0.045 / LEITURA_S,
    ),
    'PRENSA_HIDRAULICA': dict(
        medidas={
            'temperatura': Medida(56.5, 1.0, desgaste=0.02, clima=0.5, queda=8.0, casas=3, atencao=2.0),
            'vibracao': Medida(1.8, 0.06, desgaste=0.003, parada=0.025, ruido_parada=0.015, atencao=0.25),
            'pressao': Medida(141.3, 1.15, desgaste=-0.04, parada=1.0, ruido_parada=0.58),
        },
        producao=('ciclos', 35.0, 3.2),     # a prensa conta ciclos; produção = ciclos - defeitos
        perdas=('defeitos', 0.0006),
        desgaste=0.035 / LEITURA_S,
    ),
    'COMPRESSOR_INDUSTRIAL': dict(
        medidas={
            'temperatura': Medida(67.6, 1.0, desgaste=0.025, clima=0.7, queda=10.0, atencao=3.0),
            'vibracao': Medida(2.69, 0.06, desgaste=0.006, parada=0.025, ruido_parada=0.015, casas=6, atencao=0.3),
            'pressao': Medida(8.07, 0.06, desgaste=-0.004, parada=0.25, ruido_parada=0.14, casas=6),
            'consumo_kw': Medida(6.51, 0.06, desgaste=0.004, parada=0.1, ruido_parada=0.06, casas=6, atencao=0.2),
        },
        desgaste=0.04 / LEITURA_S,
        horas_fixas=1200.0,                 # a API real manda sempre 1200
        conta_falhas=True,
    ),
    'ESTEIRA_TRANSPORTADORA': dict(
        lenta=Lenta('carga', 44.5, 4.0, 12.5, 30.0, 89.4, 0.9, 1),
        medidas={
            'temperatura': Medida(41.5, 0.6, lenta=0.12, clima=0.5, queda=5.3, casas=3, atencao=2.0),
            'vibracao': Medida(2.32, 0.058, lenta=0.022, parada=0.025, ruido_parada=0.015, atencao=0.3),
            'velocidade': Medida(1.93, 0.046, lenta=-0.005, parada=0.0),
        },
        horas=0.0000014,                    # horas_operacao por leitura (escala da API)
        conta_paradas=True,
    ),
    'EMBALADORA': dict(
        lenta=Lenta('velocidade', 27.5, 1.5, 4.0, 20.0, 38.0, 0.8, 1),
        medidas={
            'temperatura': Medida(47.2, 1.4, clima=0.5, queda=6.0, casas=3, atencao=2.0),
        },
        producao=('producao', 13.5, 1.7),
        perdas=('rejeitados', 0.0022),
        horas=0.0000014,
        conta_falhas=True,
    ),
}

# Tendências de longo prazo (datas no horário de Brasília; interpolação linear).
CURVAS = {
    'ritmo': [('2022-01-01', 0.90), ('2026-11-30', 1.00)],          # velocidade da linha (1 = 2026)
    'perdas': [('2022-01-01', 1.80), ('2023-03-01', 1.75),          # programa de qualidade mar-jun/2023
               ('2023-06-30', 1.35), ('2026-11-30', 1.00)],
    'falhas': [('2022-01-01', 3.4), ('2024-06-30', 2.9),            # falhas por máquina a cada 30 dias;
               ('2024-12-31', 1.8), ('2026-11-30', 1.3)],           # manutenção preditiva no 2º sem./2024
    'reparo': [('2022-01-01', 4.5), ('2026-11-30', 2.6)],           # horas (mediana) para consertar
    'micro': [('2022-01-01', 1.35), ('2024-12-31', 1.10), ('2026-11-30', 1.00)],  # microparadas da API
    'quebras': [('2022-01-01', 1.2), ('2024-06-30', 1.2),           # quebras grandes por máquina por ano
                ('2024-12-31', 0.6), ('2026-11-30', 0.5)],
}

# Paradas marcadas (horário de Brasília): dão o que contar na apresentação.
PARADAS_MARCADAS = [
    ('TORNO_CNC_01', '2026-10-19 14:10', '2026-10-20 08:40', 'FALHA', 'rolamento do eixo-árvore travou'),
    ('TORNO_CNC_01', '2026-10-20 08:40', '2026-10-20 14:20', 'MANUTENCAO', 'troca do rolamento'),
    ('COMPRESSOR_01', '2026-09-22 07:00', '2026-09-22 11:30', 'MANUTENCAO', 'troca do filtro de ar'),
    ('ESTEIRA_01', '2026-07-17 06:00', '2026-07-17 12:00', 'MANUTENCAO', 'alinhamento da correia'),
    ('*', '2026-08-26 14:20', '2026-08-26 17:05', 'PARADA', 'queda de energia na planta'),
    ('EMBALADORA_01', '2026-11-05 03:20', '2026-11-05 04:35', 'FALHA', 'seladora travou'),
    ('EMBALADORA_01', '2026-11-08 17:45', '2026-11-08 18:50', 'FALHA', 'seladora travou'),
    ('EMBALADORA_01', '2026-11-10 08:00', '2026-11-10 16:30', 'MANUTENCAO', 'ajuste da seladora'),
    ('PRENSA_HIDRAULICA_01', '2026-11-14 22:00', '2026-11-15 14:00', 'MANUTENCAO', 'revisão geral da matriz'),
]

# Desvios graduais: mexem em medidas, perdas e alertas antes de uma parada marcada.
# Com rampa, o efeito cresce de zero (no início) até o valor (no fim).
DESVIOS = [
    dict(maquina='TORNO_CNC_01', inicio='2026-10-05', fim='2026-10-19 14:10', rampa=True,
         somar={'vibracao': 0.9, 'temperatura': 3.0}, perdas=1.6, atencao=0.35),
    dict(maquina='COMPRESSOR_01', inicio='2026-09-14', fim='2026-09-22 07:00', rampa=False,
         somar={'temperatura': 6.0, 'consumo_kw': 0.6}, atencao=0.25),
    dict(maquina='ESTEIRA_01', inicio='2026-06-08', fim='2026-07-17 06:00', rampa=False, atolamentos=4.0),
    dict(maquina='EMBALADORA_01', inicio='2026-11-03', fim='2026-11-10 08:00', rampa=False, perdas=2.5),
    dict(maquina='PRENSA_HIDRAULICA_01', inicio='2026-11-02', fim='2026-11-14 22:00', rampa=True, perdas=3.0),
]


# ---------------------------------------------------------------------------
# Configuração e banco
# ---------------------------------------------------------------------------

def sair(mensagem: str):
    print(mensagem, file=sys.stderr)
    sys.exit(1)


def ler_json(caminho: Path) -> dict:
    if not caminho.exists():
        return {}
    texto = caminho.read_text(encoding='utf-8-sig')
    # appsettings aceita comentários e vírgula sobrando; o json do Python não.
    texto = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or '', texto, flags=re.S)
    texto = re.sub(r',(\s*[}\]])', r'\1', texto)
    return json.loads(texto)


def configuracao():
    """Connection string 'Banco', seção Pi3 e URL do backend, na mesma prioridade do backend."""
    base = ler_json(PASTA_BACKEND / 'appsettings.json')
    local = ler_json(PASTA_BACKEND / 'appsettings.Local.json')
    pi3 = {**base.get('Pi3', {}), **local.get('Pi3', {})}
    for chave, valor in os.environ.items():
        if chave.lower().startswith('pi3__'):
            pi3[chave[5:]] = valor
    conexao = (os.environ.get('ConnectionStrings__Banco')
               or local.get('ConnectionStrings', {}).get('Banco')
               or base.get('ConnectionStrings', {}).get('Banco'))
    if not conexao:
        sair('Connection string "Banco" não encontrada: confira backend/Pi3.Backend/appsettings.Local.json '
             '(docs/como-rodar.md).')
    url = os.environ.get('URLS') or os.environ.get('ASPNETCORE_URLS') or local.get('Urls') or base.get('Urls') \
        or 'http://localhost:5080'
    return conexao, pi3, url.split(';')[0].rstrip('/')


class Banco:
    """MySQL pelo cliente de linha de comando. A senha fica num arquivo temporário
    legível só pelo usuário, nunca na linha de comando."""

    def __init__(self, conexao: str):
        partes = {}
        for item in conexao.split(';'):
            if '=' in item:
                chave, valor = item.split('=', 1)
                partes[chave.strip().lower().replace(' ', '')] = valor.strip()

        def pegar(*nomes, padrao=''):
            return next((partes[n] for n in nomes if n in partes), padrao)

        cliente = shutil.which('mysql')
        if not cliente:
            sair('Cliente "mysql" não encontrado no PATH (vem com o MySQL Server ou o pacote mysql-client).')
        aspas = lambda v: '"' + v.replace('\\', '\\\\').replace('"', '\\"') + '"'  # noqa: E731
        descritor, self.arquivo = tempfile.mkstemp(prefix='pi3-', suffix='.cnf')
        with os.fdopen(descritor, 'w', encoding='utf-8') as f:
            f.write('[client]\n')
            f.write(f"host={pegar('server', 'host', 'datasource', 'address', padrao='127.0.0.1')}\n")
            f.write(f"port={pegar('port', padrao='3306')}\n")
            f.write(f"user={aspas(pegar('userid', 'uid', 'user', 'username', padrao='root'))}\n")
            f.write(f"password={aspas(pegar('password', 'pwd'))}\n")
        os.chmod(self.arquivo, 0o600)
        self.comando = [cliente, f'--defaults-extra-file={self.arquivo}', '--default-character-set=utf8mb4',
                        pegar('database', 'initialcatalog', padrao='pi3')]

    def consultar(self, sql: str) -> list:
        r = subprocess.run(self.comando + ['--batch', '--skip-column-names', '-e', sql],
                           capture_output=True, text=True, encoding='utf-8')
        if r.returncode != 0:
            sair(f'Erro do MySQL: {r.stderr.strip()}')
        return [linha.split('\t') for linha in r.stdout.splitlines()]

    def executar(self, caminho: Path):
        """Roda um arquivo .sql. Em erro o cliente para e a transação aberta é desfeita."""
        with open(caminho, 'rb') as entrada:
            r = subprocess.run(self.comando, stdin=entrada, capture_output=True)
        if r.returncode != 0:
            sair('Erro do MySQL; nada foi gravado (a transação foi desfeita):\n'
                 + r.stderr.decode('utf-8', 'replace').strip())

    def fechar(self):
        try:
            os.remove(self.arquivo)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Tempo: tudo em segundos UTC (epoch); dia, semana, mês e ano no fuso do backend
# ---------------------------------------------------------------------------

class Relogio:
    def __init__(self, fuso_minutos: int):
        self.fuso = fuso_minutos * 60
        self.tz = timezone(timedelta(minutes=fuso_minutos))

    def local(self, texto: str) -> int:
        """'AAAA-MM-DD' ou 'AAAA-MM-DD HH:MM' no horário local → segundos UTC."""
        formato = '%Y-%m-%d %H:%M' if ' ' in texto else '%Y-%m-%d'
        return int(datetime.strptime(texto, formato).replace(tzinfo=self.tz).timestamp())

    def inicio_dia(self, t: int) -> int:
        return (t + self.fuso) // DIA * DIA - self.fuso

    def campos(self, t: int) -> time.struct_time:
        return time.gmtime(t + self.fuso)

    def texto(self, t: int) -> str:
        return time.strftime('%d/%m/%Y %H:%M', self.campos(t))


def sql_data(t: int) -> str:
    return time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(t))


def ler_data(texto: str) -> int:
    return int(datetime.strptime(texto, '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc).timestamp())


class Curva:
    def __init__(self, relogio: Relogio, pontos):
        self.x = [relogio.local(d) for d, _ in pontos]
        self.y = [v for _, v in pontos]
        self.maximo = max(self.y)

    def __call__(self, t: float) -> float:
        x, y = self.x, self.y
        if t <= x[0]:
            return y[0]
        if t >= x[-1]:
            return y[-1]
        i = bisect.bisect_right(x, t)
        return y[i - 1] + (t - x[i - 1]) / (x[i] - x[i - 1]) * (y[i] - y[i - 1])


# ---------------------------------------------------------------------------
# Episódios: (início, fim, status, conta). "conta" marca paradas que sobem os
# contadores de falhas/paradas. O resto do tempo a máquina está OPERANDO.
# ---------------------------------------------------------------------------

def chegadas(rng, ini, fim, taxa_max, taxa):
    """Processo de Poisson com taxa variável (por segundo), por afinamento."""
    t = ini
    while True:
        t += rng.expovariate(taxa_max)
        if t >= fim:
            return
        if rng.random() * taxa_max <= taxa(t):
            yield t


def encaixar(colocados: list, candidatos: list) -> list:
    """Junta candidatos que não se sobrepõem aos já colocados (nem entre si)."""
    candidatos.sort()
    aceitos, j, n, fim_anterior = [], 0, len(colocados), -1
    for ep in candidatos:
        a, b = ep[0], ep[1]
        if b <= a or a < fim_anterior:
            continue
        while j < n and colocados[j][1] <= a:
            j += 1
        if j < n and colocados[j][0] < b:
            continue
        aceitos.append(ep)
        fim_anterior = b
    return list(heapq.merge(colocados, aceitos))


def desvios_da(maquina: str, rel: Relogio) -> list:
    saida = []
    for d in DESVIOS:
        if d['maquina'] == maquina:
            saida.append({**d, 'ini': rel.local(d['inicio']), 'fim_t': rel.local(d['fim'])})
    return saida


def intensidade(desvio: dict, t: float) -> float:
    """0 fora do desvio; dentro, 1 (ou a rampa de 0 a 1)."""
    if t < desvio['ini'] or t >= desvio['fim_t']:
        return 0.0
    if not desvio['rampa']:
        return 1.0
    return (t - desvio['ini']) / (desvio['fim_t'] - desvio['ini'])


def episodios(maquina: str, tipo: str, ini: int, fim: int, rel: Relogio, curvas: dict, semente) -> list:
    # Um gerador por sorteio que percorre a janela: aumentar o fim só acrescenta
    # episódios no final, e o passado sai igual em toda execução.
    rng = lambda nome: random.Random(f'{semente}:{maquina}:{nome}')  # noqa: E731
    camadas = []

    # 0) férias coletivas de 24/12 a 01/01: planta desligada, sem leituras
    ano_ini, ano_fim = rel.campos(ini).tm_year, rel.campos(fim).tm_year
    camadas.append([(rel.local(f'{a}-12-24'), rel.local(f'{a + 1}-01-02'), FORA, False)
                    for a in range(ano_ini - 1, ano_fim + 1)])

    # 1) paradas marcadas e atolamentos dos desvios
    marcadas = [(rel.local(a), rel.local(b), status, True)
                for m, a, b, status, _ in PARADAS_MARCADAS if m in (maquina, '*')]
    r = rng('desvios')
    for d in desvios_da(maquina, rel):
        if d.get('atolamentos'):
            taxa = d['atolamentos'] / DIA
            for t in chegadas(r, d['ini'], d['fim_t'], taxa, lambda _t: taxa):
                marcadas.append((int(t), int(t + r.uniform(15, 40) * 60), 'PARADA', True))
    camadas.append(marcadas)

    # 2) falhas, quebras grandes e preventivas, ao acaso
    grandes = []
    r = rng('falhas')
    taxa = lambda t: curvas['falhas'](t) / (30 * DIA)  # noqa: E731
    for t in chegadas(r, ini, fim, curvas['falhas'].maximo / (30 * DIA), taxa):
        duracao = min(16.0, max(0.5, r.lognormvariate(math.log(curvas['reparo'](t)), 0.6))) * HORA
        a, b = int(t), int(t + duracao)
        grandes.append((a, b, 'FALHA', True))
        if r.random() < 0.5:
            grandes.append((b, b + int(r.uniform(0.5, 3) * HORA), 'MANUTENCAO', False))
    r = rng('quebras')
    taxa = lambda t: curvas['quebras'](t) / (365 * DIA)  # noqa: E731
    for t in chegadas(r, ini, fim, curvas['quebras'].maximo / (365 * DIA), taxa):
        a = int(t)
        b = a + int(r.uniform(20, 60) * HORA)
        grandes.append((a, b, 'FALHA', True))
        grandes.append((b, b + int(r.uniform(4, 10) * HORA), 'MANUTENCAO', False))
    r = rng('preventivas')
    t = ini + r.uniform(0, 40) * DIA
    while t < fim:
        domingo = rel.inicio_dia(int(t))
        domingo += ((6 - rel.campos(domingo).tm_wday) % 7) * DIA   # próximo domingo
        a = domingo + 6 * HORA
        grandes.append((a, a + int(r.uniform(4, 8) * HORA), 'MANUTENCAO', False))
        t += r.uniform(32, 48) * DIA
    camadas.append(grandes)

    # 3) microparadas e micromanutenções no ritmo da API (o simulador foi calibrado com elas)
    r = rng('micro')
    taxa_m, taxa_p = 1 / (2000 * LEITURA_S), 1 / (1500 * LEITURA_S)
    total, mult = taxa_m + taxa_p, curvas['micro'].maximo
    micro, t = [], float(ini)
    while True:
        t += r.expovariate(total * mult)
        if t >= fim:
            break
        if r.random() * mult > curvas['micro'](t):
            continue
        if r.random() < taxa_m / total:
            status, leituras = 'MANUTENCAO', r.randint(24, 72)
        else:
            status, leituras = 'PARADA', r.randint(12, 36)
        a = int(t)
        b = a + int(leituras * LEITURA_S)
        micro.append((a, b, status, False))
        t = b
    camadas.append(micro)

    # 4) alertas com a máquina operando
    atencao = []
    r = rng('atencao')
    for t in chegadas(r, ini, fim, 1 / (4 * DIA), lambda _t: 1 / (4 * DIA)):
        atencao.append((int(t), int(t + r.uniform(10, 45) * 60), 'ATENCAO', False))
    if tipo == 'COMPRESSOR_INDUSTRIAL':   # tardes quentes de verão
        r = rng('verao')
        dia = rel.inicio_dia(ini)
        while dia < fim:
            if rel.campos(dia).tm_mon in (12, 1, 2, 3) and r.random() < 0.3:
                a = dia + int((13 + r.uniform(0, 3)) * HORA)
                atencao.append((a, a + int(r.uniform(20, 90) * 60), 'ATENCAO', False))
            dia += DIA
    r = rng('atencao-desvios')
    for d in desvios_da(maquina, rel):
        if d.get('atencao'):
            media = 40 * 60
            maximo = d['atencao'] / media
            for t in chegadas(r, d['ini'], d['fim_t'], maximo, lambda t, d=d: d['atencao'] * intensidade(d, t) / media):
                atencao.append((int(t), int(t + min(120 * 60, max(600, r.expovariate(1 / media)))), 'ATENCAO', False))
    camadas.append(atencao)

    colocados = []
    for camada in camadas:
        colocados = encaixar(colocados, [ep for ep in camada if ep[1] > ini and ep[0] < fim])
    return colocados


# ---------------------------------------------------------------------------
# Estatísticas de um trecho (mesmos campos e mesma regra de soma da síntese do backend)
# ---------------------------------------------------------------------------

class Acum:
    """Igual ao acumulador da síntese do backend (Transformacoes/Sintese.cs)."""
    __slots__ = ('n', 'soma', 'sq', 'mn', 'mx', 'prim', 'ult', 'inc')

    def __init__(self):
        self.n, self.inc = 0, None

    def mesclar(self, n, soma, sq, mn, mx, prim, ult, inc):
        if self.n == 0:
            self.soma, self.sq, self.mn, self.mx, self.prim = 0.0, 0.0, mn, mx, prim
        self.n += n
        self.soma += soma
        self.sq += sq
        if mn < self.mn:
            self.mn = mn
        if mx > self.mx:
            self.mx = mx
        self.ult = ult
        if inc is not None:
            self.inc = inc if self.inc is None else self.inc + inc

    def juntar(self, outro: 'Acum'):
        self.mesclar(outro.n, outro.soma, outro.sq, outro.mn, outro.mx, outro.prim, outro.ult, outro.inc)


def z_extremo(k: int) -> float:
    return min(3.3, math.sqrt(2 * math.log(k))) if k > 1 else 0.0


def estat_medida(rng, k, m0, m1, s, piso, teto, casas):
    """k leituras com média indo de m0 a m1 e ruído s."""
    if k == 1:
        v = round(min(teto, max(piso, (m0 + m1) / 2 + rng.gauss(0, s))), casas)
        return 1, v, v * v, v, v, v, v, None
    media = (m0 + m1) / 2
    var = s * s + (m1 - m0) ** 2 / 12
    z = z_extremo(k)
    lo, hi = (m0, m1) if m0 <= m1 else (m1, m0)
    mn = round(max(piso, lo - z * s * (0.8 + 0.2 * rng.random())), casas)
    mx = round(min(teto, hi + z * s * (0.8 + 0.2 * rng.random())), casas)
    prim = round(min(mx, max(mn, m0 + rng.gauss(0, s))), casas)
    ult = round(min(mx, max(mn, m1 + rng.gauss(0, s))), casas)
    return k, media * k, (k - 1) * var + k * media * media, mn, mx, prim, ult, None


def estat_contador(k, v0, delta, casas):
    """Contador que sobe delta ao longo de k leituras (a primeira já inclui o seu passo)."""
    if delta == 0:
        v = round(v0, casas)
        return k, v * k, v * v * k, v, v, v, v, 0.0
    passo = delta / k
    prim, ult = round(v0 + passo, casas), round(v0 + delta, casas)
    media = v0 + passo * (k + 1) / 2
    sq = (k - 1) * passo * passo * (k * k - 1) / 12 + k * media * media if k > 1 else media * media
    return k, media * k, sq, prim, ult, prim, ult, delta


def poisson(rng, lam: float) -> int:
    if lam <= 0:
        return 0
    if lam > 30:
        return max(0, round(rng.gauss(lam, math.sqrt(lam))))
    limite, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limite:
            return k
        k += 1


# ---------------------------------------------------------------------------
# Simulação hora a hora de uma máquina
# ---------------------------------------------------------------------------

def simular_maquina(maquina, tipo, atributos, ini, fim, rel, curvas, clima_dia, semente, receber):
    """Chama receber(hora, status, atributos) para cada hora com leituras."""
    modelo = MODELOS[tipo]
    eps = episodios(maquina, tipo, ini, fim, rel, curvas, semente)
    rng = random.Random(f'{semente}:{maquina}:valores')
    desvios = desvios_da(maquina, rel)

    medidas = [(c, m) for c, m in modelo['medidas'].items() if c in atributos]
    lenta = modelo.get('lenta')
    if lenta and lenta.atributo not in atributos:
        lenta = None
    nome_prod, pecas, ruido_pecas = modelo.get('producao', (None, 0.0, 0.0))
    nome_perda, taxa_perda = modelo.get('perdas', (None, 0.0))
    prensa = nome_prod == 'ciclos'
    taxa_desgaste = modelo.get('desgaste', 0.0) if 'desgaste' in atributos else 0.0
    desgaste_medio = taxa_desgaste * 2000 * LEITURA_S
    tem = {c: c in atributos for c in ('producao', 'ciclos', 'defeitos', 'rejeitados', 'falhas', 'paradas',
                                       'horas_operacao', 'desgaste')}

    contador = defaultdict(float)
    contador['horas_operacao'] = modelo.get('horas_fixas', 0.0)
    desgaste = 0.0
    parada_desde = None      # quando a máquina deixou de operar (para o resfriamento)
    x_lenta = lenta.media if lenta else 0.0
    p, n_eps = 0, len(eps)

    def efeito_desgaste(d):
        return min(d, 2 * desgaste_medio) - desgaste_medio

    for h in range(ini, fim, HORA):
        h2 = h + HORA
        if lenta:
            ruido = lenta.desvio_hora * math.sqrt(1 - lenta.persistencia ** 2)
            x_lenta = lenta.media + lenta.persistencia * (x_lenta - lenta.media) + rng.gauss(0, ruido)
            x_lenta = min(lenta.maximo, max(lenta.minimo, x_lenta))

        # trechos da hora: episódios e, entre eles, OPERANDO
        trechos, t, q = [], h, p
        while q < n_eps and eps[q][1] <= h:
            q += 1
        while t < h2:
            if q < n_eps and eps[q][0] < h2:
                ep = eps[q]
                a, b = max(ep[0], t), min(ep[1], h2)
                if a > t:
                    trechos.append((t, a, 'OPERANDO', None))
                trechos.append((a, b, ep[2], ep))
                t = b
                if ep[1] <= h2:
                    q += 1
                else:
                    break
            else:
                trechos.append((t, h2, 'OPERANDO', None))
                t = h2
        p = q
        if all(tr[2] == FORA for tr in trechos):
            if parada_desde is None:
                parada_desde = h
            continue

        campos = rel.campos(h)
        clima = clima_dia[(h + rel.fuso) // DIA] + 1.5 * math.cos(2 * math.pi * (campos.tm_hour - 15) / 24)
        ritmo = curvas['ritmo'](h)
        fator_perdas = curvas['perdas'](h)
        somar = defaultdict(float)
        for d in desvios:
            forca = intensidade(d, h + HORA / 2)
            if forca:
                for c, v in d.get('somar', {}).items():
                    somar[c] += v * forca
                if d.get('perdas'):
                    fator_perdas *= 1 + (d['perdas'] - 1) * forca

        status = {}
        acum = defaultdict(Acum)
        for a, b, est, ep in trechos:
            if est == FORA:
                if parada_desde is None:
                    parada_desde = a
                continue
            seg = b - a
            k = max(1, round(seg / LEITURA_S))
            opera = est in OPERA
            if opera:
                parada_desde = None
            elif parada_desde is None:
                parada_desde = a
            s = status.setdefault(est, [0.0, 0])
            s[0] += seg
            s[1] += k

            d0 = desgaste
            d1 = d0 + taxa_desgaste * seg * rng.uniform(0.9, 1.1) if opera else d0

            for codigo, m in medidas:
                if opera:
                    base = (m.media + m.clima * clima + m.lenta * (x_lenta - (lenta.media if lenta else 0))
                            + somar.get(codigo, 0.0) + (m.atencao if est == 'ATENCAO' else 0.0))
                    m0 = base + m.desgaste * efeito_desgaste(d0)
                    m1 = base + m.desgaste * efeito_desgaste(d1)
                    ruido = math.hypot(m.ruido, m.lenta * lenta.desvio_interno) if (lenta and m.lenta) else m.ruido
                elif m.parada is not None:
                    m0 = m1 = m.parada
                    ruido = m.ruido_parada
                else:
                    # temperatura: cai na hora e depois esfria até o ambiente
                    quente = m.media + m.clima * clima + m.desgaste * efeito_desgaste(d0) - m.queda
                    ambiente = AMBIENTE + clima
                    m0 = ambiente + (quente - ambiente) * math.exp(-(a - parada_desde) / ESFRIAR_S)
                    m1 = ambiente + (quente - ambiente) * math.exp(-(b - parada_desde) / ESFRIAR_S)
                    ruido = m.ruido
                acum[codigo].mesclar(*estat_medida(rng, k, m0, m1, ruido, m.piso, m.teto, m.casas))

            if lenta:
                if opera:
                    acum[lenta.atributo].mesclar(*estat_medida(
                        rng, k, x_lenta, x_lenta, lenta.desvio_interno, lenta.minimo, lenta.maximo, lenta.casas))
                else:
                    acum[lenta.atributo].mesclar(*estat_medida(rng, k, 0.0, 0.0, 0.0, 0.0, 0.0, lenta.casas))

            # contadores
            if nome_prod:
                feitas = max(0, round(pecas * ritmo * k + rng.gauss(0, ruido_pecas * math.sqrt(k)))) if opera else 0
                if nome_perda and tem[nome_perda]:
                    efeito = 0.75 + 0.25 * min((d0 + d1) / 2 / desgaste_medio, 3) if desgaste_medio else 1.0
                    perdas = poisson(rng, feitas * taxa_perda * fator_perdas * efeito)
                    acum[nome_perda].mesclar(*estat_contador(k, contador[nome_perda], perdas, 0))
                    contador[nome_perda] += perdas
                else:
                    perdas = 0
                if prensa and tem['ciclos']:
                    acum['ciclos'].mesclar(*estat_contador(k, contador['ciclos'], feitas, 0))
                    contador['ciclos'] += feitas
                    feitas -= perdas
                if tem['producao']:
                    acum['producao'].mesclar(*estat_contador(k, contador['producao'], feitas, 0))
                    contador['producao'] += feitas
            if tem['desgaste']:
                acum['desgaste'].mesclar(*estat_contador(k, desgaste, d1 - d0, 6))
            if tem['horas_operacao']:
                subiu = modelo.get('horas', 0.0) * k if opera else 0.0
                acum['horas_operacao'].mesclar(*estat_contador(k, contador['horas_operacao'], subiu, 6))
                contador['horas_operacao'] += subiu
            comecou = ep is not None and a == ep[0] and ep[3]
            for codigo, sobe in (('falhas', comecou and est == 'FALHA' and modelo.get('conta_falhas')),
                                 ('paradas', comecou and modelo.get('conta_paradas'))):
                if tem[codigo]:
                    salto = 1 if sobe else 0
                    linha = estat_contador(k, contador[codigo] + salto, 0, 0)
                    acum[codigo].mesclar(*linha[:7], float(salto))
                    contador[codigo] += salto

            desgaste = d1
            if est == 'MANUTENCAO' and ep is not None and b == ep[1]:
                desgaste = 0.0   # a manutenção zera o desgaste (como no simulador)

        receber(h, status, acum)


# ---------------------------------------------------------------------------
# Inserir
# ---------------------------------------------------------------------------

def atributos_do_modelo(tipo: str) -> set:
    """Tudo o que o modelo gera para o tipo (usado se o banco ainda não aprendeu os atributos do tipo)."""
    m = MODELOS[tipo]
    nomes = set(m['medidas'])
    if m.get('lenta'):
        nomes.add(m['lenta'].atributo)
    if m.get('producao'):
        nomes |= {m['producao'][0], 'producao'}
    if m.get('perdas'):
        nomes.add(m['perdas'][0])
    for chave, nome in (('desgaste', 'desgaste'), ('conta_falhas', 'falhas'), ('conta_paradas', 'paradas')):
        if m.get(chave):
            nomes.add(nome)
    if m.get('horas') or m.get('horas_fixas'):
        nomes.add('horas_operacao')
    return nomes


def numero(x) -> str:
    if x is None:
        return 'NULL'
    if isinstance(x, int):
        return str(x)
    return format(x, '.10g')


def linhas_resumo(g, inicio, maquina_id, status, acum, ids_status, ids_atributo):
    data = f"'{sql_data(inicio)}'"
    atr = [f'({g},{data},{maquina_id},{ids_atributo[c]},{a.n},{numero(a.soma)},{numero(a.sq)},{numero(a.mn)},'
           f'{numero(a.mx)},{numero(a.prim)},{numero(a.ult)},{numero(a.inc)})'
           for c, a in sorted(acum.items(), key=lambda item: ids_atributo[item[0]])]
    sts = [f'({g},{data},{maquina_id},{ids_status[e]},{numero(round(s[0], 3))},{s[1]})'
           for e, s in sorted(status.items(), key=lambda item: ids_status[item[0]])]
    return atr, sts


def escrever_inserts(arquivo, tabela, colunas, linhas):
    for i in range(0, len(linhas), LINHAS_POR_INSERT):
        arquivo.write(f'INSERT INTO {tabela} ({colunas}) VALUES\n')
        arquivo.write(',\n'.join(linhas[i:i + LINHAS_POR_INSERT]))
        arquivo.write(';\n')


COLUNAS_ATR = 'granularidade, inicio, maquina_id, atributo_id, n, soma, soma_quadrados, minimo, maximo, primeiro, ultimo, incremento'
COLUNAS_STS = 'granularidade, inicio, maquina_id, status_id, segundos, leituras'


def chaves(db, g, de, ate) -> set:
    sql = ' UNION '.join(
        f"SELECT DISTINCT DATE_FORMAT(inicio, '%Y-%m-%d %H:%i:%s'), maquina_id FROM {t} "
        f"WHERE granularidade = {g} AND inicio >= '{sql_data(de)}' AND inicio < '{sql_data(ate)}'"
        for t in ('resumo_atributo', 'resumo_status'))
    return {(ler_data(d), int(m)) for d, m in db.consultar(sql)}


def horas_com_brutos(db, de, ate) -> set:
    sql = (f"SELECT DISTINCT DATE_FORMAT(instante, '%Y-%m-%d %H:00:00'), maquina_id FROM leitura "
           f"WHERE instante >= '{sql_data(de)}' AND instante < '{sql_data(ate)}'")
    return {(ler_data(d), int(m)) for d, m in db.consultar(sql)}


def linhas_backup(db, filtro_hora: str, filtro_dia: str) -> tuple:
    def valores(tabela, colunas):
        selecao = colunas.replace('inicio', "DATE_FORMAT(inicio, '%Y-%m-%d %H:%i:%s')")
        sql = (f"SELECT {selecao} FROM {tabela} "
               f"WHERE (granularidade = {G_HORA} AND {filtro_hora}) OR (granularidade = {G_DIA} AND {filtro_dia}) "
               f"ORDER BY granularidade, inicio, maquina_id")
        return ['(' + ','.join(f"'{v}'" if i == 1 else v for i, v in enumerate(linha)) + ')'
                for linha in db.consultar(sql)]
    return valores('resumo_atributo', COLUNAS_ATR), valores('resumo_status', COLUNAS_STS)


def ler_backup() -> tuple:
    texto = ARQUIVO_BACKUP.read_text(encoding='utf-8')
    inicios = [ler_data(v) for v in re.findall(r'^-- inicio: (.+)$', texto, re.M)]
    fins = [ler_data(v) for v in re.findall(r'^-- fim: (.+)$', texto, re.M)]
    if not inicios or not fins:
        sair(f'{ARQUIVO_BACKUP.name} está incompleto (sem as linhas "-- inicio:" e "-- fim:").')
    return min(inicios), min(fins), max(fins), texto


def guardar_backup(db, rel, inicio, fim):
    """Antes de gravar: copia os resumos reais (hora e dia) para o arquivo de backup.
    Na primeira vez, tudo; nas seguintes, só o que entrou depois do último fim."""
    if ARQUIVO_BACKUP.exists():
        _, _, fim_anterior, _ = ler_backup()
        filtro_hora = f"inicio >= '{sql_data(fim_anterior)}'"
        filtro_dia = f"inicio > '{sql_data(rel.inicio_dia(fim_anterior))}'"
        cabecalho = f'\n-- Complemento de {time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())} UTC\n'
    else:
        filtro_hora = filtro_dia = 'TRUE'
        cabecalho = ('-- Resumos REAIS guardados por database/04_dados_ficticios.py antes de inserir dados fictícios.\n'
                     '-- Usado por "python3 database/04_dados_ficticios.py remover". Não edite nem apague enquanto\n'
                     '-- houver dados fictícios no banco. Datas em UTC.\n')
    atr, sts = linhas_backup(db, filtro_hora, filtro_dia)
    with open(ARQUIVO_BACKUP, 'a', encoding='utf-8') as f:
        f.write(cabecalho)
        f.write(f'-- inicio: {sql_data(inicio)}\n-- fim: {sql_data(fim)}\n')
        for tabela, colunas, linhas in (('resumo_atributo', COLUNAS_ATR, atr), ('resumo_status', COLUNAS_STS, sts)):
            for i in range(0, len(linhas), LINHAS_POR_INSERT):
                f.write(f'INSERT IGNORE INTO {tabela} ({colunas}) VALUES\n')
                f.write(',\n'.join(linhas[i:i + LINHAS_POR_INSERT]))
                f.write(';\n')
    return len(atr) + len(sts)


def inserir(args):
    conexao, pi3, url = configuracao()
    rel = Relogio(int(pi3.get('FusoMinutos', -180)))
    retencao_dias = float(pi3.get('RetencaoHoraDias', 90))
    curvas = {nome: Curva(rel, pontos) for nome, pontos in CURVAS.items()}

    agora = int(time.time())
    fim = agora // HORA * HORA                                   # a hora atual fica para a coleta real
    inicio = rel.inicio_dia(rel.local(args.desde))
    inicio_horas = max(inicio, rel.inicio_dia(agora - max(0, math.ceil(retencao_dias) - 1) * DIA))
    if inicio >= fim:
        sair('--desde precisa ser anterior a hoje.')

    db = Banco(conexao)
    try:
        maquinas = [(int(i), c, t) for i, c, t in db.consultar(
            'SELECT m.id, m.codigo, t.codigo FROM maquina m JOIN tipo_maquina t ON t.id = m.tipo_id ORDER BY m.id')]
        ids_atributo = {c: int(i) for i, c in db.consultar('SELECT id, codigo FROM atributo')}
        ids_status = {c: int(i) for i, c in db.consultar('SELECT id, codigo FROM status_maquina')}
        do_tipo = defaultdict(set)
        for t, a in db.consultar('SELECT t.codigo, a.codigo FROM atributo_tipo_maquina x '
                                 'JOIN tipo_maquina t ON t.id = x.tipo_id JOIN atributo a ON a.id = x.atributo_id'):
            do_tipo[t].add(a)
        faltando = [s for s in ('OPERANDO', 'ATENCAO', 'MANUTENCAO', 'PARADA', 'FALHA') if s not in ids_status]
        if faltando:
            sair(f'Status não cadastrados: {", ".join(faltando)} (o backend cria ao iniciar).')
        alvos = [(i, c, t) for i, c, t in maquinas if t in MODELOS]
        if not alvos:
            sair('Nenhuma máquina cadastrada. Rode o backend uma vez com a API ligada para cadastrar as máquinas.')

        existentes_hora = chaves(db, G_HORA, inicio_horas, fim) | horas_com_brutos(db, inicio_horas, fim)
        existentes_dia = chaves(db, G_DIA, inicio, inicio_horas)

        # clima: estação do ano + tempo de cada dia, igual para todas as máquinas
        r = random.Random(f'{args.semente}:clima')
        clima_dia, ruido = {}, 0.0
        for d in range((inicio + rel.fuso) // DIA - 1, (fim + rel.fuso) // DIA + 2):
            ruido = 0.7 * ruido + r.gauss(0, 1.5 * math.sqrt(1 - 0.49))
            dia_do_ano = time.gmtime(d * DIA).tm_yday
            clima_dia[d] = 4.0 * math.cos(2 * math.pi * (dia_do_ano - 15) / 365.25) + ruido

        linhas_atr, linhas_sts = [], []
        contagem = defaultdict(lambda: [0, 0])     # máquina → [horas, dias] inseridos
        painel = Painel(rel)
        primeira_hora = None
        primeiro_dado = fim

        for maquina_id, codigo, tipo in alvos:
            atributos = do_tipo.get(tipo) or atributos_do_modelo(tipo)
            dia_atual = {'inicio': None, 'status': None, 'acum': None}

            def fechar_dia():
                nonlocal primeiro_dado
                d = dia_atual
                if d['inicio'] is not None and d['status'] and (d['inicio'], maquina_id) not in existentes_dia:
                    a, s = linhas_resumo(G_DIA, d['inicio'], maquina_id, d['status'], d['acum'], ids_status, ids_atributo)
                    linhas_atr.extend(a)
                    linhas_sts.extend(s)
                    contagem[codigo][1] += 1
                    primeiro_dado = min(primeiro_dado, d['inicio'])

            def receber(h, status, acum):
                nonlocal primeira_hora, primeiro_dado
                painel.somar(h, status, acum)
                if h >= inicio_horas:
                    if (h, maquina_id) not in existentes_hora:
                        a, s = linhas_resumo(G_HORA, h, maquina_id, status, acum, ids_status, ids_atributo)
                        linhas_atr.extend(a)
                        linhas_sts.extend(s)
                        contagem[codigo][0] += 1
                        primeira_hora = h if primeira_hora is None else min(primeira_hora, h)
                        primeiro_dado = min(primeiro_dado, h)
                    return
                dia = rel.inicio_dia(h)
                if dia != dia_atual['inicio']:
                    fechar_dia()
                    dia_atual.update(inicio=dia, status={}, acum=defaultdict(Acum))
                for e, (seg, n) in status.items():
                    s = dia_atual['status'].setdefault(e, [0.0, 0])
                    s[0] += seg
                    s[1] += n
                for c, a in acum.items():
                    dia_atual['acum'][c].juntar(a)

            simular_maquina(codigo, tipo, atributos, inicio, fim, rel, curvas, clima_dia, args.semente, receber)
            fechar_dia()

        print(f'Janela fictícia: {rel.texto(inicio)} a {rel.texto(fim)} (horário de Brasília)')
        print(f'  por dia até {rel.texto(inicio_horas)}; por hora depois (como a retenção de {retencao_dias:g} dias deixaria)')
        for _, codigo, _ in alvos:
            horas, dias = contagem[codigo]
            print(f'  {codigo:<22} {dias:5d} dias e {horas:5d} horas novas')
        print(f'  {len(linhas_atr) + len(linhas_sts)} linhas de resumo')
        painel.imprimir()

        if args.simular:
            print('\n--simular: nada foi gravado.')
            return
        if not linhas_atr:
            print('\nNada a inserir: todas as horas e dias da janela já têm dados.')
            return

        guardadas = guardar_backup(db, rel, inicio, fim)
        print(f'\nResumos reais guardados em {ARQUIVO_BACKUP.relative_to(RAIZ)} ({guardadas} linhas novas).')

        # Reabre a síntese: dias a partir da primeira hora nova; semana, mês e ano do zero.
        reabrir = ''
        if primeira_hora is not None:
            reabrir += (f"UPDATE sintese_controle SET processado_ate = LEAST(processado_ate, "
                        f"'{sql_data(rel.inicio_dia(primeira_hora))}') WHERE granularidade = {G_DIA};\n")
        reabrir += 'UPDATE sintese_controle SET processado_ate = NULL WHERE granularidade IN (3, 4, 5);\n'
        with tempfile.NamedTemporaryFile('w', suffix='.sql', delete=False, encoding='utf-8') as f:
            caminho = Path(f.name)
            f.write('START TRANSACTION;\n')
            escrever_inserts(f, 'resumo_atributo', COLUNAS_ATR, linhas_atr)
            escrever_inserts(f, 'resumo_status', COLUNAS_STS, linhas_sts)
            f.write(reabrir)
            f.write('COMMIT;\n')
        try:
            db.executar(caminho)
        finally:
            caminho.unlink(missing_ok=True)
        print('Dados fictícios gravados.')

        hoje = rel.inicio_dia(fim)

        def pronto():
            """Dias recalculados até hoje e semana, mês e ano desde o começo do histórico."""
            dia = db.consultar("SELECT IFNULL(DATE_FORMAT(processado_ate, '%Y-%m-%d %H:%i:%s'), '') "
                               f"FROM sintese_controle WHERE granularidade = {G_DIA}")
            if not dia or not dia[0][0] or ler_data(dia[0][0]) < hoje:
                return False
            for g in (3, 4, 5):
                menor = db.consultar("SELECT IFNULL(DATE_FORMAT(MIN(inicio), '%Y-%m-%d %H:%i:%s'), '') "
                                     f"FROM resumo_status WHERE granularidade = {g}")[0][0]
                if not menor or ler_data(menor) > primeiro_dado:
                    return False
            return True

        if not args.nao_esperar:
            aguardar_sintese(db, url, pronto, reabrir)
    finally:
        db.fechar()


def ciclo_da_sintese(url: str):
    """(fim do último ciclo, ok, erro) da síntese segundo /api/saude; None se o backend não responder."""
    try:
        with urllib.request.urlopen(f'{url}/api/saude', timeout=3) as resposta:
            sintese = json.load(resposta).get('sintese') or {}
            return sintese.get('ultimoCiclo') or '', sintese.get('ok'), sintese.get('erro')
    except Exception:
        return None


def aguardar_sintese(db, url: str, pronto=None, reabrir_sql: str | None = None):
    """Espera o backend recalcular (a síntese roda a cada minuto). Dois ciclos completos depois da
    gravação garantem um ciclo inteiro que já começou vendo os dados novos."""
    estado = ciclo_da_sintese(url)
    if estado is None:
        print(f'O backend não respondeu em {url}: o recálculo de semanas, meses e anos acontece quando ele iniciar.')
        return
    print('Aguardando o backend recalcular dias, semanas, meses e anos', end='', flush=True)
    visto, ciclos, reaberto = estado[0], 0, False
    limite = time.time() + 300
    while time.time() < limite:
        time.sleep(5)
        estado = ciclo_da_sintese(url)
        if estado is None:
            print('\nO backend parou de responder; o recálculo continua quando ele voltar.')
            return
        if estado[0] != visto:
            visto, ciclos = estado[0], ciclos + 1
            if estado[1] is False:
                print(f'\nA síntese do backend falhou: {estado[2]}')
                return
        if ciclos >= 2:
            if pronto is None or pronto():
                print(' pronto.')
                return
            if reabrir_sql and not reaberto:
                # Um ciclo que já estava rodando pode ter regravado o controle: reabre de novo.
                db.consultar(reabrir_sql)
                reaberto, ciclos = True, 0
        print('.', end='', flush=True)
    print('\nAinda não terminou; acompanhe em /api/saude (campo "sintese").')


# ---------------------------------------------------------------------------
# Resumo do que foi gerado (para conferir antes/depois)
# ---------------------------------------------------------------------------

class Painel:
    """Indicadores da planta (mesmas contas do backend) sobre os dados gerados."""

    def __init__(self, rel: Relogio):
        self.rel = rel
        self.periodos = {'ano': defaultdict(lambda: defaultdict(float)),
                         'mes': defaultdict(lambda: defaultdict(float)),
                         'semana': defaultdict(lambda: defaultdict(float))}

    def somar(self, h, status, acum):
        c = self.rel.campos(h)
        semana = self.rel.inicio_dia(h) - c.tm_wday * DIA
        for nome, chave in (('ano', c.tm_year), ('mes', (c.tm_year, c.tm_mon)), ('semana', semana)):
            p = self.periodos[nome][chave]
            for e, (seg, _) in status.items():
                p['op' if e in OPERA else 'man' if e == 'MANUTENCAO' else 'par'] += seg / HORA
            for codigo in ('producao', 'defeitos', 'rejeitados', 'falhas'):
                if codigo in acum and acum[codigo].inc:
                    p[codigo] += acum[codigo].inc

    def imprimir(self):
        def linha(rotulo, p):
            perdas = p['defeitos'] + p['rejeitados']
            conhecido = p['op'] + p['man'] + p['par']
            disp = p['op'] / conhecido if conhecido else 0
            taxa = perdas / (p['producao'] + perdas) if p['producao'] else 0
            print(f'  {rotulo:<12} {p["producao"]:>15,.0f} {disp:>9.1%} {taxa:>9.3%} {p["falhas"]:>7.0f}'
                  f' {p["man"]:>8.0f} {p["par"]:>8.0f}'.replace(',', '.'))
        cab = f'  {"":<12} {"produção":>15} {"disponib.":>9} {"perdas":>9} {"falhas":>7} {"h manut":>8} {"h parada":>8}'
        print('\nIndicadores da planta calculados só com os dados gerados:')
        print(cab)
        for ano, p in sorted(self.periodos['ano'].items()):
            linha(str(ano), p)
        print(cab.replace(' ' * 12, 'mês'.ljust(12), 1))
        for (ano, mes), p in sorted(self.periodos['mes'].items())[-12:]:
            linha(f'{mes:02d}/{ano}', p)
        print(cab.replace(' ' * 12, 'semana de'.ljust(12), 1))
        for semana, p in sorted(self.periodos['semana'].items())[-8:]:
            linha(time.strftime('%d/%m/%Y', self.rel.campos(semana)), p)


# ---------------------------------------------------------------------------
# Remover
# ---------------------------------------------------------------------------

def remover(args):
    if not ARQUIVO_BACKUP.exists():
        sair(f'Não achei {ARQUIVO_BACKUP.relative_to(RAIZ)}: sem ele não dá para separar o fictício do real.\n'
             'Para zerar leituras e resumos (real e fictício juntos): database/03_apagar_leituras.sql.')
    conexao, pi3, url = configuracao()
    rel = Relogio(int(pi3.get('FusoMinutos', -180)))
    inicio, fim_primeiro, fim_ultimo, texto = ler_backup()
    db = Banco(conexao)
    caminho = None
    try:
        with tempfile.NamedTemporaryFile('w', suffix='.sql', delete=False, encoding='utf-8') as f:
            caminho = Path(f.name)
            f.write('START TRANSACTION;\n')
            for tabela in ('resumo_atributo', 'resumo_status'):
                f.write(f"DELETE FROM {tabela} WHERE granularidade = {G_HORA} "
                        f"AND inicio >= '{sql_data(inicio)}' AND inicio < '{sql_data(fim_ultimo)}';\n")
                f.write(f"DELETE FROM {tabela} WHERE granularidade = {G_DIA} "
                        f"AND inicio >= '{sql_data(inicio)}' AND inicio <= '{sql_data(rel.inicio_dia(fim_ultimo))}';\n")
                f.write(f'DELETE FROM {tabela} WHERE granularidade IN (3, 4, 5);\n')
            f.write(texto)   # devolve os resumos reais
            f.write(f"\nUPDATE sintese_controle SET processado_ate = LEAST(processado_ate, "
                    f"'{sql_data(rel.inicio_dia(fim_primeiro))}') WHERE granularidade = {G_DIA};\n")
            f.write('UPDATE sintese_controle SET processado_ate = NULL WHERE granularidade IN (3, 4, 5);\n')
            f.write('COMMIT;\n')
        db.executar(caminho)
        print('Dados fictícios removidos; os resumos reais foram devolvidos.')
        if ciclo_da_sintese(url) is not None:
            # Um ciclo da síntese que já estava rodando pode regravar o dia, a semana, o mês e o
            # ano atuais com o que leu antes da remoção, e um período sem dados não é recalculado
            # de novo. Depois de dois ciclos, repetir a remoção deixa só o real.
            aguardar_sintese(db, url)
            db.executar(caminho)
            aguardar_sintese(db, url)
        else:
            print(f'O backend não respondeu em {url}: semanas, meses e anos serão recalculados quando ele iniciar.')
        ARQUIVO_BACKUP.unlink()
    finally:
        if caminho is not None:
            caminho.unlink(missing_ok=True)
        db.fechar()


def main():
    parser = argparse.ArgumentParser(description='Histórico fictício de resumos para a apresentação (tático e estratégico).')
    parser.add_argument('acao', nargs='?', choices=['inserir', 'remover'], default='inserir')
    parser.add_argument('--desde', default='2022-01-01', help='primeiro dia do histórico (AAAA-MM-DD, padrão 2022-01-01)')
    parser.add_argument('--semente', default='2026', help='mesma semente, mesmos dados (padrão 2026)')
    parser.add_argument('--simular', action='store_true', help='só mostra o que seria gerado, sem gravar')
    parser.add_argument('--nao-esperar', action='store_true',
                        help='ao inserir, não espera o backend recalcular semana, mês e ano')
    args = parser.parse_args()
    (remover if args.acao == 'remover' else inserir)(args)


if __name__ == '__main__':
    main()
