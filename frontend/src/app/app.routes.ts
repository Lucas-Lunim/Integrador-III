import { inject } from '@angular/core';
import { Routes } from '@angular/router';
import { Sessao, exigeArea, somenteDeslogado } from './acesso/sessao';

const monitor = () => import('./niveis/monitor/monitor');
/** Raiz e endereços desconhecidos: tela inicial do perfil (ou o login, sem sessão). */
const inicioDoPerfil = () => inject(Sessao).inicio();

// Acesso (protótipo, ver docs/usuarios.md): operacional vê os painéis operacionais;
// tático, os operacionais e o tático; estratégico, só o estratégico; dev, tudo.
export const routes: Routes = [
  { path: '', pathMatch: 'full', redirectTo: inicioDoPerfil },
  { path: 'login', title: 'Entrar · Monitor Industrial', data: { secao: 'Entrar', semMenu: true }, canActivate: [somenteDeslogado], loadComponent: () => import('./acesso/login') },
  { path: 'operacional', title: 'Visão geral · Monitor Industrial', data: { tela: 'geral', secao: 'Visão geral' }, canActivate: [exigeArea('operacional')], loadComponent: monitor },
  { path: 'operacional/:maquina', title: 'Equipamento · Monitor Industrial', data: { tela: 'maquina', secao: 'Equipamento' }, canActivate: [exigeArea('operacional')], loadComponent: monitor },
  { path: 'alertas', title: 'Alertas do recorte · Monitor Industrial', data: { tela: 'alertas', secao: 'Alertas do recorte' }, canActivate: [exigeArea('operacional')], loadComponent: monitor },
  { path: 'tatico', title: 'Tático · Monitor Industrial', data: { secao: 'Tático' }, canActivate: [exigeArea('tatico')], loadComponent: () => import('./niveis/tatico/tatico') },
  { path: 'estrategico', title: 'Estratégico · Monitor Industrial', data: { secao: 'Estratégico' }, canActivate: [exigeArea('estrategico')], loadComponent: () => import('./niveis/estrategico/estrategico') },
  { path: '**', redirectTo: inicioDoPerfil },
];
