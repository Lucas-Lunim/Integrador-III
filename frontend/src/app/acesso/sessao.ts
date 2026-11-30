import { Injectable, computed, inject, signal } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';

/** Agrupamento das telas para o controle de acesso. */
export type Area = 'operacional' | 'tatico' | 'estrategico';
export type Perfil = 'operacional' | 'tatico' | 'estrategico' | 'dev';

export interface Usuario {
  login: string;
  perfil: Perfil;
}

/**
 * Áreas liberadas para cada perfil. A primeira é a tela inicial do perfil.
 * - operacional: os dois painéis operacionais (Visão geral e Alertas) e o detalhe do equipamento;
 * - tatico: os operacionais e o tático;
 * - estrategico: só o estratégico;
 * - dev: tudo.
 */
export const AREAS_DO_PERFIL: Record<Perfil, readonly Area[]> = {
  operacional: ['operacional'],
  tatico: ['operacional', 'tatico'],
  estrategico: ['estrategico'],
  dev: ['operacional', 'tatico', 'estrategico'],
};

export const NOME_DO_PERFIL: Record<Perfil, string> = {
  operacional: 'Operacional',
  tatico: 'Tático',
  estrategico: 'Estratégico',
  dev: 'DEV',
};

export const NOME_DA_AREA: Record<Area, string> = {
  operacional: 'Operacional (Visão geral e Alertas)',
  tatico: 'Tático',
  estrategico: 'Estratégico',
};

const INICIO_DA_AREA: Record<Area, string> = {
  operacional: '/operacional',
  tatico: '/tatico',
  estrategico: '/estrategico',
};

/**
 * PROTÓTIPO: contas fixas no frontend, todas com a mesma senha, sem banco de
 * dados e sem verificação no backend (as rotas /api continuam abertas).
 * Lista e limitações em docs/usuarios.md.
 */
export const SENHA_DEMONSTRACAO = 'pi3';
export const CONTAS: readonly Usuario[] = [
  { login: 'operacional', perfil: 'operacional' },
  { login: 'tatico', perfil: 'tatico' },
  { login: 'estrategico', perfil: 'estrategico' },
  { login: 'dev', perfil: 'dev' },
];

const CHAVE = 'pi3.sessao';

/** Guarda só o login; o perfil vem sempre da lista de contas. */
function contaSalva(): Usuario | null {
  try {
    const login = sessionStorage.getItem(CHAVE);
    return CONTAS.find((c) => c.login === login) ?? null;
  } catch {
    return null;
  }
}

/**
 * Quem está logado. Fica no sessionStorage: atualizar a página mantém a
 * sessão; fechar a aba ou clicar em "Sair" encerra.
 */
@Injectable({ providedIn: 'root' })
export class Sessao {
  readonly usuario = signal<Usuario | null>(contaSalva());
  readonly areas = computed(() => {
    const u = this.usuario();
    return u ? AREAS_DO_PERFIL[u.perfil] : [];
  });
  /** Tela inicial do perfil (ou o login, sem sessão). */
  readonly inicio = computed(() => {
    const primeira = this.areas()[0];
    return primeira ? INICIO_DA_AREA[primeira] : '/login';
  });
  /** Aviso mostrado quando a guarda barra uma área; some na navegação seguinte. */
  readonly aviso = signal<{ texto: string; destino: string } | null>(null);

  pode(area: Area): boolean {
    return this.areas().includes(area);
  }

  /** Devolve false se o usuário ou a senha não conferirem. */
  entrar(login: string, senha: string): boolean {
    const conta = CONTAS.find((c) => c.login === login.trim().toLowerCase());
    if (!conta || senha !== SENHA_DEMONSTRACAO) return false;
    try {
      sessionStorage.setItem(CHAVE, conta.login);
    } catch {
      // Sem sessionStorage (navegação privada restrita): a sessão vale até recarregar.
    }
    this.aviso.set(null);
    this.usuario.set(conta);
    return true;
  }

  sair() {
    try {
      sessionStorage.removeItem(CHAVE);
    } catch {
      // nada a limpar
    }
    this.aviso.set(null);
    this.usuario.set(null);
  }
}

/*
 * Guardas das rotas. São canActivate (e não canMatch) para receber o endereço
 * completo, com os parâmetros (?condicao=Crítica), e devolver a pessoa ao
 * mesmo ponto depois do login. O código de cada tela só é baixado depois que
 * a guarda libera, então quem não tem acesso nem recebe o código da área.
 */

/** Sem login, vai para /login lembrando a tela; sem permissão, vai para a tela inicial do perfil com aviso. */
export const exigeArea =
  (area: Area): CanActivateFn =>
  (_rota, estado) => {
    const sessao = inject(Sessao);
    const router = inject(Router);
    const usuario = sessao.usuario();
    if (!usuario) {
      return router.createUrlTree(['/login'], { queryParams: { voltar: estado.url } });
    }
    if (sessao.pode(area)) return true;
    const destino = sessao.inicio();
    sessao.aviso.set({
      texto: `O perfil ${NOME_DO_PERFIL[usuario.perfil]} não tem acesso ao painel ${NOME_DA_AREA[area]}.`,
      destino,
    });
    return router.parseUrl(destino);
  };

/** Quem já entrou não vê a tela de login. */
export const somenteDeslogado: CanActivateFn = () => {
  const sessao = inject(Sessao);
  return sessao.usuario() ? inject(Router).parseUrl(sessao.inicio()) : true;
};
