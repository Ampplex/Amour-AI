import { Routes } from '@angular/router';
import { LandingScreenComponent } from './screens/landing/landing.component';

export const routes: Routes = [
  { path: '', component: LandingScreenComponent },
  {
    path: 'app',
    loadComponent: () =>
      import('./screens/start/start.component').then((m) => m.StartScreenComponent),
  },
  { path: 'p/:id', redirectTo: '/tabs/home', pathMatch: 'full' },
  {
    path: 'login',
    loadComponent: () =>
      import('./screens/login/login.component').then((m) => m.LoginScreenComponent),
  },
  {
    path: 'signup',
    loadComponent: () =>
      import('./screens/signup/signup.component').then((m) => m.SignupScreenComponent),
  },
  {
    path: 'forgot-password',
    loadComponent: () =>
      import('./screens/forgot-password/forgot-password.component').then(
        (m) => m.ForgotPasswordScreenComponent
      ),
  },
  {
    path: 'tabs',
    loadComponent: () =>
      import('./screens/tabs-shell/tabs-shell.component').then((m) => m.TabsShellComponent),
    children: [
      { path: '', redirectTo: 'home', pathMatch: 'full' },
      {
        path: 'home',
        loadComponent: () =>
          import('./screens/tabs/home/home.component').then((m) => m.HomeScreenComponent),
      },
      {
        path: 'personas',
        loadComponent: () =>
          import('./screens/tabs/personas/personas.component').then(
            (m) => m.PersonasScreenComponent
          ),
      },
      {
        path: 'chats',
        loadComponent: () =>
          import('./screens/tabs/chats/chats.component').then((m) => m.ChatsScreenComponent),
      },
      {
        path: 'create',
        loadComponent: () =>
          import('./screens/tabs/create/create.component').then((m) => m.CreateScreenComponent),
      },
      {
        path: 'profile',
        loadComponent: () =>
          import('./screens/tabs/profile/profile.component').then(
            (m) => m.ProfileScreenComponent
          ),
      },
    ],
  },
  { path: '**', redirectTo: '' },
];
