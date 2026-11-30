import { Component, inject, input, signal } from '@angular/core';
import { Router } from '@angular/router';
import {
  AREAS_DO_PERFIL,
  CONTAS,
  NOME_DA_AREA,
  NOME_DO_PERFIL,
  Perfil,
  SENHA_DEMONSTRACAO,
  Sessao,
} from './sessao';

@Component({
  selector: 'app-login',
  template: `
    <main class="login">
      <div class="cartao-login">
        <section class="lado-marca" aria-label="Monitor Industrial">
          <span class="brand"
            ><span class="brand-icon" aria-hidden="true"><i></i><i></i><i></i></span
            ><span
              >Monitor<br />
              Industrial</span
            ></span
          >
          <p>Dados das máquinas em três níveis: operacional, tático e estratégico.</p>
          <span class="rodape-marca"
            ><span class="footer-mark">PI</span> Projeto Integrador III</span
          >
        </section>

        <section class="formulario" aria-labelledby="titulo-login">
          <h1 id="titulo-login">Entrar</h1>
          <p class="descricao">O seu perfil define quais painéis você vê.</p>

          <form (submit)="entrar($event)" novalidate>
            <label for="usuario">Usuário</label>
            <input
              id="usuario"
              name="usuario"
              autocomplete="username"
              autocapitalize="none"
              spellcheck="false"
              required
              autofocus
              [value]="login()"
              (input)="login.set(valor($event)); erro.set(false)"
            />
            <label for="senha">Senha</label>
            <input
              id="senha"
              name="senha"
              type="password"
              autocomplete="current-password"
              required
              [value]="senha()"
              (input)="senha.set(valor($event)); erro.set(false)"
            />
            @if (erro()) {
              <p class="erro" role="alert">Usuário ou senha incorretos.</p>
            }
            <button type="submit" class="entrar">Entrar</button>
          </form>

          <details class="contas">
            <summary>Contas de demonstração</summary>
            <p>
              Protótipo: todas usam a senha <code>{{ senhaDemonstracao }}</code
              >. Clique no usuário para preencher.
            </p>
            <ul>
              @for (c of contas; track c.login) {
                <li>
                  <button type="button" (click)="preencher(c.login)">{{ c.login }}</button>
                  <span>{{ paineis(c.perfil) }}</span>
                </li>
              }
            </ul>
          </details>
        </section>
      </div>
    </main>
  `,
  styles: `
    .login {
      display: grid;
      place-items: center;
      min-height: 100vh;
      max-width: none;
      padding: 24px 16px;
    }
    .cartao-login {
      width: min(860px, 100%);
      display: grid;
      grid-template-columns: 290px minmax(0, 1fr);
      background: var(--paper);
      border: 1px solid var(--line);
      border-radius: 10px;
      overflow: hidden;
      box-shadow: 0 12px 32px #14262f1f;
    }
    .lado-marca {
      background: var(--nav);
      color: var(--nav-text);
      padding: 30px 24px 20px;
      display: flex;
      flex-direction: column;
      gap: 22px;
    }
    .lado-marca .brand {
      padding: 0;
    }
    .lado-marca p {
      font-size: 0.88rem;
      line-height: 1.5;
    }
    .rodape-marca {
      margin-top: auto;
      display: flex;
      align-items: center;
      gap: 8px;
      padding-top: 14px;
      border-top: 1px solid #35515a;
      font-size: 0.73rem;
    }
    .formulario {
      padding: 30px 32px 26px;
      display: grid;
      gap: 6px;
      align-content: start;
    }
    .descricao {
      color: var(--quiet);
      font-size: 0.87rem;
      margin-bottom: 14px;
    }
    form {
      display: grid;
      gap: 6px;
    }
    label {
      font-size: 0.78rem;
      margin-top: 6px;
    }
    input {
      min-height: 40px;
      padding: 8px 10px;
      border: 1px solid #bfcdd4;
      border-radius: 5px;
      background: #fff;
      color: var(--ink);
      font-size: 0.92rem;
    }
    input:hover {
      border-color: #93abb5;
    }
    .erro {
      margin-top: 6px;
      padding: 7px 10px;
      border: 1px solid #e3b4ae;
      border-radius: 5px;
      background: #fae7e4;
      color: var(--critical);
      font-size: 0.82rem;
      font-weight: 650;
    }
    .entrar {
      margin-top: 12px;
      min-height: 42px;
      border: 0;
      border-radius: 5px;
      background: var(--teal);
      color: #fff;
      font-weight: 700;
      font-size: 0.92rem;
      cursor: pointer;
    }
    .entrar:hover {
      background: #075961;
    }
    .contas {
      margin-top: 18px;
      border-top: 1px solid var(--line);
      padding-top: 12px;
      font-size: 0.8rem;
    }
    .contas summary {
      cursor: pointer;
      color: var(--teal);
      font-weight: 700;
    }
    .contas p {
      margin: 8px 0 6px;
      color: var(--quiet);
    }
    .contas ul {
      list-style: none;
      margin: 0;
      padding: 0;
      display: grid;
      gap: 2px;
    }
    .contas li {
      display: grid;
      grid-template-columns: 104px minmax(0, 1fr);
      align-items: baseline;
      gap: 8px;
      padding: 4px 0;
      border-bottom: 1px solid #edf1f2;
    }
    .contas li:last-child {
      border-bottom: 0;
    }
    .contas li button {
      justify-self: start;
      border: 0;
      background: none;
      padding: 0;
      cursor: pointer;
      color: var(--teal);
      font-weight: 700;
      text-decoration: underline;
      text-underline-offset: 2px;
    }
    .contas li span {
      color: var(--quiet);
    }
    code {
      font-family: ui-monospace, 'Cascadia Code', monospace;
      color: var(--ink);
    }
    @media (max-width: 720px) {
      .login {
        place-items: start center;
        padding: 12px;
      }
      .cartao-login {
        grid-template-columns: minmax(0, 1fr);
      }
      .lado-marca {
        padding: 18px 18px 14px;
        gap: 10px;
      }
      .lado-marca p,
      .rodape-marca {
        display: none;
      }
      .formulario {
        padding: 20px 18px;
      }
    }
  `,
})
export default class Login {
  private readonly sessao = inject(Sessao);
  private readonly router = inject(Router);

  /** Tela que a pessoa tentou abrir antes de entrar (?voltar=/alertas?condicao=Crítica). */
  readonly voltar = input<string>();

  protected readonly login = signal('');
  protected readonly senha = signal('');
  protected readonly erro = signal(false);
  protected readonly contas = CONTAS;
  protected readonly senhaDemonstracao = SENHA_DEMONSTRACAO;

  protected valor(evento: Event): string {
    return (evento.target as HTMLInputElement).value;
  }

  protected paineis(perfil: Perfil): string {
    return `${NOME_DO_PERFIL[perfil]}: ${AREAS_DO_PERFIL[perfil].map((a) => NOME_DA_AREA[a]).join(', ')}`;
  }

  protected preencher(login: string) {
    this.login.set(login);
    this.senha.set(SENHA_DEMONSTRACAO);
    this.erro.set(false);
  }

  protected entrar(evento: Event) {
    evento.preventDefault();
    if (!this.sessao.entrar(this.login(), this.senha())) {
      this.erro.set(true);
      this.senha.set('');
      return;
    }
    // Só caminhos internos; se o perfil não puder ver a tela pedida, a guarda leva à tela inicial dele.
    const destino = this.voltar();
    const interno =
      destino?.startsWith('/') && !destino.startsWith('//') && !destino.startsWith('/login');
    this.router.navigateByUrl(interno ? destino! : this.sessao.inicio());
  }
}
