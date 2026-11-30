# Usuários para entrar no painel

O painel tem um **protótipo de login**. Cada usuário tem um perfil, e o perfil define quais painéis ele vê. Todos usam a mesma senha.

## Contas

**Senha de todos os usuários: `pi3`**

| Usuário | Perfil | Painéis que vê | Tela inicial |
|---|---|---|---|
| `operacional` | Operacional | Visão geral e Alertas do recorte (os dois operacionais), com o detalhe de cada equipamento | Visão geral |
| `tatico` | Tático | Os dois operacionais e o Tático | Visão geral |
| `estrategico` | Estratégico | Só o Estratégico | Estratégico |
| `dev` | DEV | Todos | Visão geral |

O usuário não diferencia maiúsculas de minúsculas; a senha, sim. As contas também aparecem na tela de login, no bloco recolhido **"Contas de demonstração"**: clicar no usuário preenche o formulário.

## Como funciona

- **Entrada:** quem abre o painel sem estar logado vai para a tela de login (`/login`). Depois de entrar, volta para a tela que tinha pedido, ou vai para a tela inicial do perfil.
- **Menu lateral:** mostra só os painéis do perfil.
- **Acesso direto pelo endereço:** abrir um painel sem permissão (por exemplo, o `estrategico` digitando `/tatico`) leva à tela inicial do perfil, com o aviso "O perfil … não tem acesso ao painel …".
- **Código das telas:** o navegador nem baixa o código de um painel sem permissão.
- **Sessão:** atualizar a página mantém o login. Fechar a aba ou clicar em **Sair** (no canto superior direito) encerra.

## Limitações do protótipo

Isto demonstra os perfis, **não é um controle de acesso seguro**:

- **As contas e a senha ficam no código do frontend**, em `frontend/src/app/acesso/sessao.ts`. Quem abrir o código do site consegue vê-las.
- **O backend não confere quem está pedindo.** As rotas `/api/...` e o canal ao vivo (SignalR) continuam abertos: quem chamar a API direto recebe os dados de qualquer painel.
- **O banco de dados e o backend não foram alterados.**

Para virar um controle de acesso de verdade, os próximos passos seriam:
1. Criar uma tabela de usuários no banco, com a senha guardada em hash (bcrypt ou Argon2), nunca em texto.
2. Fazer o login no backend e devolver um token ou cookie de sessão.
3. Exigir o perfil em cada rota `/api` e no hub SignalR.

## Como mudar os usuários ou os acessos

Tudo fica em `frontend/src/app/acesso/sessao.ts`:

- `CONTAS`: os usuários e o perfil de cada um;
- `SENHA_DEMONSTRACAO`: a senha única;
- `AREAS_DO_PERFIL`: os painéis de cada perfil (a primeira área da lista é a tela inicial).

Depois de mudar, compile de novo as telas (`npm run build` em `frontend/`, ou `./rodar.sh`, que recompila sozinho).
