import { DOCUMENT } from '@angular/common';
import { Component, computed, inject } from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter, map } from 'rxjs';
import { NOME_DO_PERFIL, Sessao } from './acesso/sessao';
import { Relogio } from './dados/relogio';
import { haQuanto } from './dados/formatos';
import { SaudePainel } from './dados/saude-painel';

@Component({
  selector: 'app-root',
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  templateUrl: './app.html',
  // Na tela de login, sem barra lateral: o conteúdo ocupa a página toda.
  host: { '[class.tela-cheia]': 'telaCheia()' },
})
export class App {
  private readonly documento = inject(DOCUMENT);
  private readonly router = inject(Router);
  private readonly saudePainel = inject(SaudePainel);
  private readonly relogio = inject(Relogio);
  protected readonly sessao = inject(Sessao);
  protected readonly nomePerfil = NOME_DO_PERFIL;

  private readonly navegacoes = this.router.events.pipe(filter((evento) => evento instanceof NavigationEnd));
  private readonly dadosDaRota = toSignal(
    this.navegacoes.pipe(map(() => this.router.routerState.snapshot.root.firstChild?.data ?? {})),
    { initialValue: null },
  );
  protected readonly titulo = computed(() => this.dadosDaRota()?.['secao'] ?? 'Visão geral');
  /**
   * Esconde barra lateral e topo na tela de login. Antes da primeira navegação,
   * quem não tem sessão certamente vai para o login: assim a casca não pisca.
   */
  protected readonly telaCheia = computed(() => {
    const dados = this.dadosDaRota();
    return dados ? !!dados['semMenu'] : !this.sessao.usuario();
  });

  protected readonly situacao = computed(() => {
    const s = this.saudePainel.dados();
    if (this.saudePainel.falhou()) return { classe: 'erro', texto: 'Backend fora do ar', detalhe: '' };
    if (!s) return { classe: '', texto: 'Conectando…', detalhe: '' };
    if (!s.pronto) return { classe: 'erro', texto: 'Aguardando banco de dados', detalhe: '' };
    if (!s.coleta.ok) return { classe: 'erro', texto: 'Coleta com falha', detalhe: s.coleta.erro ?? '' };
    if (!s.banco.ok) return { classe: '', texto: 'Banco indisponível', detalhe: s.banco.erro ?? '' };
    return { classe: 'ok', texto: `Coleta ok · ${haQuanto(s.coleta.ultimaTentativa, this.relogio.agora())}`, detalhe: '' };
  });

  constructor() {
    // O aviso de "sem acesso" vale para a tela para onde a guarda redirecionou; some na navegação seguinte.
    this.navegacoes.pipe(takeUntilDestroyed()).subscribe((evento) => {
      const aviso = this.sessao.aviso();
      if (aviso && evento.urlAfterRedirects !== aviso.destino) this.sessao.aviso.set(null);
    });
  }

  protected irAoConteudo(evento: Event) {
    evento.preventDefault();
    this.documento.getElementById('conteudo')?.focus();
  }

  protected sair() {
    this.sessao.sair();
    this.router.navigateByUrl('/login');
  }
}
