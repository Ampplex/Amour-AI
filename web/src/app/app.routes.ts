import { Routes } from '@angular/router';
import { LandingScreenComponent } from './screens/landing/landing.component';

export const routes: Routes = [
  { path: '', component: LandingScreenComponent },
  { path: '**', redirectTo: '' },
];
