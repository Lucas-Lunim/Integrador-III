# Dados fictícios para a apresentação

A coleta real ainda tem só alguns minutos de leituras (10/11 e 27/11/2026). Por isso os níveis tático e estratégico, que leem os resumos, ficam quase vazios. O script [`database/04_dados_ficticios.py`](../database/04_dados_ficticios.py) cria um **histórico inventado** de 01/01/2022 até a hora atual, para os gráficos terem o que mostrar.

> **Os números são fictícios.** Servem para demonstrar as telas. Não use para decisões reais e remova antes de coletar para valer.

## Como usar

Com o MySQL no ar (o backend pode estar rodando ou não):

| Comando | O que faz |
|---|---|
| `python3 database/04_dados_ficticios.py` | Insere o histórico ou completa o que falta até a hora atual |
| `python3 database/04_dados_ficticios.py --simular` | Mostra os indicadores que seriam gerados, sem gravar nada |
| `python3 database/04_dados_ficticios.py remover` | Apaga o fictício e devolve os resumos reais |

- A geração leva cerca de 40 s. Com o backend no ar, ele leva mais 1 a 2 min para recalcular semanas, meses e anos, e o script espera até avisar "pronto". Com o backend desligado, o recálculo acontece quando ele iniciar.
- Precisa de Python 3.8+ e do cliente `mysql` no PATH. A conexão é a mesma do backend (`backend/Pi3.Backend/appsettings.Local.json`). No Windows, use `python .\database\04_dados_ficticios.py`, com a pasta `bin` do MySQL Server no PATH.
- Pode rodar quantas vezes quiser, porque só preenche horas e dias vazios. A mesma semente (`--semente`, padrão 2026) gera sempre os mesmos dados. `--desde AAAA-MM-DD` muda o início do histórico.

**No dia da apresentação, rode o script de novo pouco antes de apresentar.** Ele completa o histórico até a hora atual. A semana e o mês em andamento aparecem parciais e com "vs. anterior" negativo. Para mostrar um período fechado, escolha o anterior em **Ver**.

## O que os dados mostram

Ritmos, faixas de valores e status seguem as leituras reais da API, com o mesmo comportamento do simulador. São cerca de 13 mil peças por hora no torno e 25 mil ciclos por hora na prensa, com microparadas e micromanutenções de poucos minutos. Por cima disso, há uma história para contar.

### Estratégico (meses e anos)

| Período | O que aconteceu | Onde aparece |
|---|---|---|
| 2022 a 2026 | Linha 10% mais rápida, menos falhas e reparos mais curtos | Disponibilidade de 91,5% para 94,1%; produção crescendo até 2025 |
| mar. a jun./2023 | Programa de qualidade | Taxa de perdas de 0,22% (2022) para 0,14% (2026) |
| 2º semestre/2024 | Manutenção preditiva | Falhas novas: de 63 a 74 por ano até 2024, 38 em 2025 e 34 em 2026 |
| 24/12 a 01/01, todo ano | Férias coletivas: planta desligada, sem leituras | Dezembro com menos produção e cobertura de cerca de 74% |

"Falhas novas" soma o contador de falhas, que a API só envia no compressor e na embaladora.

### Tático (semanas e meses de 2026)

| Quando | Máquina | O que aconteceu |
|---|---|---|
| 08/06 a 17/07 | Esteira 01 | Atolamentos (uns 4 por dia); alinhamento da correia em 17/07 |
| 26/08, 14:20 a 17:05 | Todas | Queda de energia |
| 14 a 22/09 | Compressor 01 | Superaquecimento (+6 °C, alertas); troca do filtro em 22/09 |
| 05 a 19/10 | Torno CNC 01 | Vibração subindo (rolamento gasto) e alertas; falha em 19/10 às 14:10, 18 h parado; rolamento trocado em 20/10 |
| 03 a 10/11 | Embaladora 01 | Rejeitos 2,5 vezes maiores e duas falhas da seladora; ajuste em 10/11, das 08:00 às 16:30 |
| 02 a 14/11 | Prensa 01 | Defeitos subindo (matriz gasta); revisão geral de 14/11 22:00 a 15/11 14:00 |

Exemplos para mostrar em **Tático → Semanal**:

- semana de 12/10: a vibração do torno sobe;
- semana de 19/10: a disponibilidade do torno cai para cerca de 83%;
- semana de 09/11: a disponibilidade da prensa cai para cerca de 87%, e a taxa de perdas da planta já vinha subindo desde a semana de 02/11.

## Real e fictício

- As leituras reais ficam como estão. O script só preenche horas e dias **sem** dados e não toca na hora atual, que fica para a coleta.
- O nível operacional (tempo real) não muda, porque mostra só o que a API envia.
- Antes de gravar, o script guarda os resumos reais em `database/04_dados_ficticios.backup.sql` (fora do Git). O `remover` usa esse arquivo para devolver exatamente o real. **Não apague o arquivo** enquanto houver dados fictícios no banco. Sem ele, a única limpeza é o `database/03_apagar_leituras.sql`, que apaga o real e o fictício juntos.
- Há uma exceção na remoção. Leituras reais coletadas no mesmo dia de uma execução, depois dela, só são separadas enquanto as horas desse dia existirem (90 dias).

## Como funciona

Os dados entram no mesmo formato que a síntese do backend grava, sem mudar a estrutura do banco:

- resumos por **hora** nos últimos 89 dias e por **dia** antes disso, como a retenção de 90 dias deixaria;
- o script reabre a síntese em `sintese_controle`, e o **próprio backend** recalcula dias, semanas, meses e anos a partir desses resumos;
- a simulação anda hora a hora, máquina por máquina. Primeiro sorteia episódios de status (falhas, manutenções, paradas, alertas, férias). Depois calcula, em cada trecho, médias, mínimos, máximos e contadores com as mesmas regras de soma da síntese.

Os parâmetros ficam no início do script: `MODELOS` (máquinas), `CURVAS` (tendências), `PARADAS_MARCADAS` e `DESVIOS` (eventos).
