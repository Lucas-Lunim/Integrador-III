# Projeto Integrador III — Sistema Integrado de Dados Industriais

O sistema coleta as leituras das máquinas da API industrial, grava os dados no MySQL e apresenta as informações em três níveis:

- **Operacional:** condições, alertas e leituras das máquinas.
- **Tático:** produção, perdas e disponibilidade por semana e por mês.
- **Estratégico:** tendências da planta por mês e por ano.

| Pasta | Conteúdo |
| --- | --- |
| `backend/Pi3.Backend/` | Coleta, armazenamento e API em .NET 10 |
| `frontend/` | Painel em Angular |
| `backend/Pi3.Simulador/` | Simulador da API industrial para testes |
| `database/` | Script de preparação do MySQL |
| `Documentação/` | Relatório e comandos de inicialização |

## Inicialização

Siga o [guia de inicialização](Documentação/COMO-INICIAR.md) para configurar o MySQL, atualizar o endereço da API industrial e abrir o painel em [localhost:5080](http://localhost:5080).

O painel pede login: os usuários, a senha e o que cada perfil vê estão em [docs/usuarios.md](docs/usuarios.md).

## Entrega parcial

- [Relatório da entrega parcial](Documentação/Projeto_Integrador_III_Entrega_Parcial.docx)
- [Apresentação da equipe no Canva](https://canva.link/iy6zuny0z4os2a7)

## Referências técnicas

- [Arquitetura](docs/arquitetura.md)
- [Modelo de dados](docs/modelo-de-dados.md)
- [Tratamento das leituras](docs/tratativas-de-dados.md)
- [Usuários e perfis de acesso](docs/usuarios.md)
- [Dados fictícios para a apresentação](docs/dados-ficticios.md)
