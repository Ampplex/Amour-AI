import { CommonModule } from '@angular/common';
import { Component, OnDestroy, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { AmourLogoComponent } from '../../components/amour-logo/amour-logo.component';
import { AuthService } from '../../services/auth.service';

export interface ShowcasePersona {
  id: string;
  name: string;
  firstName: string;
  jpKrTag: string;
  role: string;
  category: 'Romance' | 'Rivals' | 'Late Night' | 'Creative';
  accent: string;
  image: string;
  action: string;
  dialogue: string;
  sampleReply: string;
}

const SHOWCASE_PERSONAS: ShowcasePersona[] = [
  {
    id: 'aria',
    name: 'Aria Vance',
    firstName: 'Aria',
    jpKrTag: 'アリア // 서연',
    role: 'Midnight Confidante',
    category: 'Romance',
    accent: '#F43F5E',
    image: 'assets/personas/aria.jpg',
    action: '*tilts her chin toward the rain-streaked glass as the skyline lights catch her silver hair*',
    dialogue: '"You actually showed up before midnight. Sit down—I saved the corner seat for you."',
    sampleReply: 'Remembers your coffee order from last Tuesday and picks up the exact tension.',
  },
  {
    id: 'kaelen',
    name: 'Kaelen Mercer',
    firstName: 'Kaelen',
    jpKrTag: 'カエレン // 도현',
    role: 'Guarded Rival',
    category: 'Rivals',
    accent: '#3B82F6',
    image: 'assets/personas/kaelen.jpg',
    action: '*tucks both hands into his trench coat, rain tapping the neon-lit glass behind him*',
    dialogue: '"Tell me you did not come all this way just to pretend we are even."',
    sampleReply: 'Tracks unresolved rivalries across turns instead of folding on the first apology.',
  },
  {
    id: 'nyx',
    name: 'Nyx Sterling',
    firstName: 'Nyx',
    jpKrTag: 'ニクス // 하린',
    role: 'After-Hours Strategist',
    category: 'Late Night',
    accent: '#10B981',
    image: 'assets/personas/nyx.jpg',
    action: '*taps the emerald clip beside her temple and lowers her voice over the city hum*',
    dialogue: '"Door is locked, key stays on your device. Now tell me what actually happened."',
    sampleReply: 'Sealed end-to-end with your 256-bit local key before a single memory node is indexed.',
  },
  {
    id: 'sora',
    name: 'Sora Takahashi',
    firstName: 'Sora',
    jpKrTag: 'ソラ // 유나',
    role: 'Skyline Sound Designer',
    category: 'Creative',
    accent: '#F59E0B',
    image: 'assets/personas/sora.jpg',
    action: '*slips one headphone off her ear as warm golden dusk settles across the balcony*',
    dialogue: '"I left half the chorus unfinished on purpose—want to write the bridge together?"',
    sampleReply: 'Built in Closi Studio with custom greeting, voice cadence, and evolving shared lore.',
  },
];

const HERO_TONES = ['Romantic', 'Playful', 'Deep Lore'] as const;
const HERO_REPLY_STYLES = ['Balanced', 'Narrative', 'Concise'] as const;
const CATEGORIES = ['All', 'Romance', 'Rivals', 'Late Night', 'Creative'] as const;

@Component({
  selector: 'app-landing-screen',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink, AmourLogoComponent],
  templateUrl: './landing.component.html',
  styleUrl: './landing.component.scss',
})
export class LandingScreenComponent implements OnInit, OnDestroy {
  private readonly authService = inject(AuthService);
  private readonly router = inject(Router);

  readonly personas = SHOWCASE_PERSONAS;
  readonly categories = CATEGORIES;
  readonly tones = HERO_TONES;
  readonly replyStyles = HERO_REPLY_STYLES;

  readonly isLoggedIn = computed(() => this.authService.isLoggedIn());
  readonly activeHeroIndex = signal(0);
  readonly selectedToneIndex = signal(0);
  readonly selectedReplyIndex = signal(0);
  readonly activeCategory = signal<(typeof CATEGORIES)[number]>('All');

  readonly introActive = signal(false);
  readonly loadPercent = signal(100);

  readonly activeHeroPersona = computed(() => this.personas[this.activeHeroIndex()]);
  readonly activeTone = computed(() => this.tones[this.selectedToneIndex()]);
  readonly activeReplyStyle = computed(() => this.replyStyles[this.selectedReplyIndex()]);
  readonly filteredPersonas = computed(() => {
    const category = this.activeCategory();
    if (category === 'All') {
      return this.personas;
    }
    return this.personas.filter((item) => item.category === category);
  });

  quickEmail = '';
  emailError = '';

  private introTimerId: number | null = null;

  ngOnInit(): void {
    const prefersReducedMotion =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    if (!prefersReducedMotion && typeof window !== 'undefined') {
      this.playIntroSequence();
    }
  }

  ngOnDestroy(): void {
    this.clearIntroTimer();
  }

  playIntroSequence(): void {
    this.clearIntroTimer();
    this.introActive.set(true);
    this.loadPercent.set(3);

    const start = performance.now();
    const durationMs = 1050;

    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / durationMs);
      const eased = 1 - Math.pow(1 - progress, 3);
      this.loadPercent.set(Math.max(3, Math.round(eased * 100)));

      if (progress < 1) {
        this.introTimerId = window.requestAnimationFrame(tick);
      } else {
        this.loadPercent.set(100);
        this.introTimerId = window.setTimeout(() => {
          this.introActive.set(false);
        }, 180);
      }
    };

    this.introTimerId = window.requestAnimationFrame(tick);
  }

  skipIntro(): void {
    this.clearIntroTimer();
    this.loadPercent.set(100);
    this.introActive.set(false);
  }

  cycleHeroPersona(): void {
    this.activeHeroIndex.update((i) => (i + 1) % this.personas.length);
  }

  cycleTone(): void {
    this.selectedToneIndex.update((i) => (i + 1) % this.tones.length);
  }

  cycleReplyStyle(): void {
    this.selectedReplyIndex.update((i) => (i + 1) % this.replyStyles.length);
  }

  setCategory(cat: (typeof CATEGORIES)[number]): void {
    this.activeCategory.set(cat);
  }

  openAppDestination(): string {
    return this.isLoggedIn() ? '/tabs/home' : '/login';
  }

  handleQuickStart(): void {
    const trimmed = this.quickEmail.trim();
    if (trimmed && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) {
      this.emailError = 'Enter a valid email address or leave blank to explore.';
      return;
    }
    this.emailError = '';
    if (trimmed) {
      this.router.navigate(['/signup'], { queryParams: { email: trimmed } });
    } else {
      this.router.navigate([this.isLoggedIn() ? '/tabs/home' : '/signup']);
    }
  }

  private clearIntroTimer(): void {
    if (this.introTimerId !== null && typeof window !== 'undefined') {
      window.cancelAnimationFrame(this.introTimerId);
      window.clearTimeout(this.introTimerId);
      this.introTimerId = null;
    }
  }
}
