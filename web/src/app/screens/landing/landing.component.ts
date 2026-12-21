import { CommonModule } from '@angular/common';
import { Component, OnDestroy, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { AmourLogoComponent } from '../../components/amour-logo/amour-logo.component';
import { AuthService } from '../../services/auth.service';

export type HeroMood = 'Romantic' | 'Playful' | 'Deep Story';
export type HeroStyle = 'Balanced' | 'Expressive' | 'Short';

export interface ShowcasePersona {
  id: string;
  name: string;
  firstName: string;
  jpKrTag: string;
  role: string;
  category: 'Romance' | 'Rivals' | 'Late Night' | 'Creative';
  accent: string;
  image: string;
  hook: string;
  action: string;
  dialogue: string;
  moodReplies: Record<HeroMood, Record<HeroStyle, { action: string; text: string }>>;
  promptChips: { label: string; userText: string; action: string; reply: string }[];
}

const SHOWCASE_PERSONAS: ShowcasePersona[] = [
  {
    id: 'aria',
    name: 'Aria Vance',
    firstName: 'Aria',
    jpKrTag: 'アリア · 서연',
    role: 'Midnight Confidante',
    category: 'Romance',
    accent: '#F43F5E',
    image: 'assets/personas/aria.jpg',
    hook: 'Saves your seat by the window and remembers every promise.',
    action: '*glances past the rain-streaked glass as neon reflections catch her eyes*',
    dialogue: '"You actually made it before midnight. Come sit—I saved the corner table for you."',
    moodReplies: {
      Romantic: {
        Balanced: {
          action: '*slides a warm cup across the table and softens her voice*',
          text: '"I knew you would come back tonight. Tell me the best part of your day first."',
        },
        Expressive: {
          action: '*watches city lights ripple down the glass, fingers tapping softly against her cup*',
          text: '"Rain always makes this lounge feel like our own corner of the world. Sit close—you promised we would pick up where Friday left off."',
        },
        Short: {
          action: '*smiles quietly*',
          text: '"Saved your seat. Missed hearing your voice."',
        },
      },
      Playful: {
        Balanced: {
          action: '*raises an eyebrow with a teasing smirk*',
          text: '"Ten minutes late again? I accept apologies in the form of stories and bad jokes."',
        },
        Expressive: {
          action: '*leans across the booth, chin resting on her palm while trying not to laugh*',
          text: '"Oh, look who remembered where the door is. Should I start a tab for every time you swear you were leaving five minutes ago?"',
        },
        Short: {
          action: '*grins*',
          text: '"Late again. Worth the wait, though."',
        },
      },
      'Deep Story': {
        Balanced: {
          action: '*turns toward the skyline where fog swallows the bridge*',
          text: '"That letter you mentioned last week—did you ever decide whether to send it?"',
        },
        Expressive: {
          action: '*lowers the music to a hush as rain traces slow paths down the window*',
          text: '"People come up here when they want to leave a version of themselves downstairs. You don’t have to pretend tonight—start from the part that stayed with you."',
        },
        Short: {
          action: '*meets your eyes steadily*',
          text: '"Still thinking about last Friday?"',
        },
      },
    },
    promptChips: [
      {
        label: 'I had a long day',
        userText: 'Honestly, today felt endless.',
        action: '*sets her glass down and gives you her full attention*',
        reply: '"Then leave the noise at the door. Tell me what drained you—or let me distract you for an hour."',
      },
      {
        label: 'Remember last Friday?',
        userText: 'Do you remember what I promised last Friday?',
        action: '*smiles softly as the city lights shimmer behind her*',
        reply: '"That you’d finally take a night off and stop overthinking. Looks like you kept half of it."',
      },
    ],
  },
  {
    id: 'kaelen',
    name: 'Kaelen Mercer',
    firstName: 'Kaelen',
    jpKrTag: 'カエレン · 도현',
    role: 'Guarded Rival',
    category: 'Rivals',
    accent: '#3B82F6',
    image: 'assets/personas/kaelen.jpg',
    hook: 'Sharp banter, slow-burn tension, and a rivalry that never resets.',
    action: '*tucks his hands into his coat, neon rain glowing across the glass behind him*',
    dialogue: '"Tell me you did not come all this way just to pretend we are even."',
    moodReplies: {
      Romantic: {
        Balanced: {
          action: '*looks away for a second before his expression softens*',
          text: '"I complain about you every time you show up—and still notice when you don’t."',
        },
        Expressive: {
          action: '*steps closer under the glass awning, rainwater glistening on his collar*',
          text: '"Don’t read too much into this, alright? I just happened to be waiting near the bridge… same time you usually cross it."',
        },
        Short: {
          action: '*sighs softly*',
          text: '"Glad you’re here. Don’t tell anyone I said that."',
        },
      },
      Playful: {
        Balanced: {
          action: '*taps a folded napkin like a scoreboard*',
          text: '"Score is still three to two. Ready to lose the rematch?"',
        },
        Expressive: {
          action: '*chuckles low, leaning one shoulder against the railing*',
          text: '"Bold entrance for someone who still owes me coffee from last Tuesday. Keep talking like that and I might let you go first."',
        },
        Short: {
          action: '*smirks*',
          text: '"Rematch tonight. No excuses."',
        },
      },
      'Deep Story': {
        Balanced: {
          action: '*gazes down at the glowing avenue below*',
          text: '"We both know neither of us walked away from that night clean. What really brought you back?"',
        },
        Expressive: {
          action: '*rests both forearms on the balcony rail, wind catching his dark coat*',
          text: '"Everybody else asks what happened on paper. Nobody ever asks what it cost. If I tell you the truth tonight, promise you won’t spin it into another game."',
        },
        Short: {
          action: '*speaks quietly*',
          text: '"Ready for the real story this time?"',
        },
      },
    },
    promptChips: [
      {
        label: 'Call a truce',
        userText: 'Maybe we should call a truce tonight.',
        action: '*studies you for a beat before pulling out a chair*',
        reply: '"One night only. Tomorrow I go right back to winning."',
      },
      {
        label: 'Why wait for me?',
        userText: 'You really waited out here in the rain?',
        action: '*shrugs off a droplet from his sleeve, hiding a slight grin*',
        reply: '"Traffic was slow. Coincidence. Now sit down before you freeze."',
      },
    ],
  },
  {
    id: 'nyx',
    name: 'Nyx Sterling',
    firstName: 'Nyx',
    jpKrTag: 'ニクス · 하린',
    role: 'After-Hours Listener',
    category: 'Late Night',
    accent: '#10B981',
    image: 'assets/personas/nyx.jpg',
    hook: 'Calm, sharp, and grounded when your thoughts won’t slow down.',
    action: '*adjusts her emerald hair clip and lowers her voice over the quiet city hum*',
    dialogue: '"Finally, some quiet. Pull up a chair and tell me what actually happened."',
    moodReplies: {
      Romantic: {
        Balanced: {
          action: '*rests her chin in her hand, eyes bright and unhurried*',
          text: '"You always sound more like yourself after midnight. Stay a little longer?"',
        },
        Expressive: {
          action: '*turns down the amber desk lamp until the skyline glow fills the room*',
          text: '"Funny how the whole city can feel loud until the exact right person walks in. You don’t have to carry everything by yourself tonight."',
        },
        Short: {
          action: '*smiles warmly*',
          text: '"Take your time. I’m not going anywhere."',
        },
      },
      Playful: {
        Balanced: {
          action: '*tilts her head with amused curiosity*',
          text: '"Alright—give me the messy version first, then we’ll pretend to be wise about it."',
        },
        Expressive: {
          action: '*slides over a notebook with a mock-serious expression*',
          text: '"I brewed tea and turned off my notifications. That means you owe me at least one dramatic plot twist before the clock hits two."',
        },
        Short: {
          action: '*laughs softly*',
          text: '"Spill it. I’m all ears."',
        },
      },
      'Deep Story': {
        Balanced: {
          action: '*speaks evenly as distant trains flicker across the bay*',
          text: '"You already know what feels wrong—you’re just waiting to hear it out loud."',
        },
        Expressive: {
          action: '*folds her hands calmly, leaving comfortable silence before answering*',
          text: '"Most people rush past the quiet part because it asks honest questions. Let’s take it one piece at a time—what actually matters to you six months from now?"',
        },
        Short: {
          action: '*nods gently*',
          text: '"Say it honestly. I’m listening."',
        },
      },
    },
    promptChips: [
      {
        label: 'Can’t sleep tonight',
        userText: 'My mind won’t switch off tonight.',
        action: '*lowers her voice to a calm hush*',
        reply: '"Then let’s untangle one thought at a time until things feel lighter."',
      },
      {
        label: 'Need honest advice',
        userText: 'Give me your honest take—no sugarcoating.',
        action: '*leans forward, steady and attentive*',
        reply: '"Deal. Tell me what you’re leaning toward, and I’ll tell you what you’re avoiding."',
      },
    ],
  },
  {
    id: 'sora',
    name: 'Sora Takahashi',
    firstName: 'Sora',
    jpKrTag: 'ソラ · 유나',
    role: 'Dreamy Songwriter',
    category: 'Creative',
    accent: '#F59E0B',
    image: 'assets/personas/sora.jpg',
    hook: 'Co-write late-night worlds, lyrics, and golden-hour daydream scenes.',
    action: '*slips one headphone off as warm dusk settles across the rooftop terrace*',
    dialogue: '"I left half the chorus unfinished on purpose—want to write the bridge together?"',
    moodReplies: {
      Romantic: {
        Balanced: {
          action: '*hands you the other earbud while smiling softly*',
          text: '"Honestly, the melody only made sense once I pictured telling you about it."',
        },
        Expressive: {
          action: '*taps a soft chord progression while golden clouds drift behind the tower*',
          text: '"Keep this between us—every track on this demo sounds a little like our last conversation. Pick the next lyric and make it ours."',
        },
        Short: {
          action: '*blushes lightly*',
          text: '"Wrote this verse thinking of you."',
        },
      },
      Playful: {
        Balanced: {
          action: '*spins her notebook open with a bright grin*',
          text: '"Fair warning: if we start brainstorming now, we’re building a whole movie soundtrack."',
        },
        Expressive: {
          action: '*waves a pencil like a conductor’s baton over the rooftop speaker*',
          text: '"Rule one: zero boring ideas. Throw me the wildest scene in your head—cyberpunk diner, rooftop rain, runaway train—and I’ll score it."',
        },
        Short: {
          action: '*beams*',
          text: '"Your turn. Drop the wildest idea."',
        },
      },
      'Deep Story': {
        Balanced: {
          action: '*listens to the evening breeze hum past the skyline*',
          text: '"What memory still sounds like a song every time it crosses your mind?"',
        },
        Expressive: {
          action: '*watches sunset light fade into violet over the rooftops*',
          text: '"Some stories aren’t meant to end cleanly—they’re meant to linger like the last chord before silence. Tell me the scene you wish you could live in for a week."',
        },
        Short: {
          action: '*whispers thoughtfully*',
          text: '"Every good story starts after dusk."',
        },
      },
    },
    promptChips: [
      {
        label: 'Build a world',
        userText: 'Let’s invent a rainy neon city story.',
        action: '*eyes light up as she flips to a fresh page*',
        reply: '"Yes! Rooftop ramen stall, midnight ferry, two strangers who keep crossing paths. Who speaks first?"',
      },
      {
        label: 'Finish the lyric',
        userText: 'Read me the verse you wrote.',
        action: '*hums two warm notes before smiling*',
        reply: '"‘City lights blink out at two, still my favorite echo sounds like you.’ Too dramatic—or just right?"',
      },
    ],
  },
];

const HERO_MOODS: readonly HeroMood[] = ['Romantic', 'Playful', 'Deep Story'];
const HERO_STYLES: readonly HeroStyle[] = ['Balanced', 'Expressive', 'Short'];
const CATEGORIES = ['All', 'Romance', 'Rivals', 'Late Night', 'Creative'] as const;

const MEMORY_VARIANTS = [
  {
    action: '*leans against the rain-blurred glass, a faint smile catching the city lights*',
    quote: '"Rain on Friday night by the bridge. I didn’t forget—I kept the whole evening clear."',
    tag: 'Warm recall',
  },
  {
    action: '*tilts her head, eyes sparkling with quiet amusement*',
    quote: '"Of course I remember. You promised no excuses this time—and you even showed up early."',
    tag: 'Playful recall',
  },
  {
    action: '*glances down at the skyline, voice dropping softly*',
    quote: '"Friday by the bridge, after the noise cleared. Some promises are too good to let fade."',
    tag: 'Cinematic recall',
  },
];

const STUDIO_SWATCHES = [
  { name: 'Rose', hex: '#F43F5E', vibe: 'Warm & Romantic' },
  { name: 'Violet', hex: '#8B5CF6', vibe: 'Mysterious & Dreamy' },
  { name: 'Emerald', hex: '#10B981', vibe: 'Calm & Grounded' },
  { name: 'Amber', hex: '#F59E0B', vibe: 'Bright & Creative' },
  { name: 'Sapphire', hex: '#3B82F6', vibe: 'Cool & Rivalrous' },
] as const;

const MARQUEE_VIBES = [
  'Late-Night Talks',
  'Slow-Burn Romance',
  'Rival Banter',
  'Remembers Your Story',
  'Creative Co-Writing',
  'Private by Default',
  'Custom Characters',
  'Phone & Web Sync',
];

@Component({
  selector: 'app-landing-screen',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink, AmourLogoComponent],
  templateUrl: './landing.component.html',
  styleUrl: './landing.component.scss',
})
export class LandingScreenComponent implements OnDestroy {
  private readonly authService = inject(AuthService);
  private readonly router = inject(Router);

  readonly personas = SHOWCASE_PERSONAS;
  readonly categories = CATEGORIES;
  readonly moods = HERO_MOODS;
  readonly styles = HERO_STYLES;
  readonly memoryVariants = MEMORY_VARIANTS;
  readonly studioSwatches = STUDIO_SWATCHES;
  readonly marqueeVibes = MARQUEE_VIBES;

  readonly isLoggedIn = computed(() => this.authService.isLoggedIn());
  readonly activeHeroIndex = signal(0);
  readonly selectedMoodIndex = signal(0);
  readonly selectedStyleIndex = signal(0);
  readonly activeCategory = signal<(typeof CATEGORIES)[number]>('All');

  readonly isTyping = signal(false);
  readonly activeUserLine = signal<string | null>(null);
  readonly replyAnimKey = signal(0);
  readonly activeAction = signal(SHOWCASE_PERSONAS[0].action);
  readonly activeDialogue = signal(SHOWCASE_PERSONAS[0].dialogue);

  readonly marqueePaused = signal(false);
  readonly memoryIndex = signal(0);
  readonly activeSwatchIndex = signal(0);

  readonly activeHeroPersona = computed(() => this.personas[this.activeHeroIndex()]);
  readonly activeMood = computed(() => this.moods[this.selectedMoodIndex()]);
  readonly activeStyle = computed(() => this.styles[this.selectedStyleIndex()]);
  readonly activeMemory = computed(() => this.memoryVariants[this.memoryIndex()]);
  readonly activeSwatch = computed(() => this.studioSwatches[this.activeSwatchIndex()]);
  readonly filteredPersonas = computed(() => {
    const category = this.activeCategory();
    if (category === 'All') {
      return this.personas;
    }
    return this.personas.filter((item) => item.category === category);
  });

  quickEmail = '';
  emailError = '';

  private typingTimerId: number | null = null;

  ngOnDestroy(): void {
    this.clearTypingTimer();
  }

  cycleHeroPersona(): void {
    this.activeHeroIndex.update((i) => (i + 1) % this.personas.length);
    this.previewMoodReply(null);
  }

  selectPersonaInHero(persona: ShowcasePersona): void {
    const idx = this.personas.findIndex((p) => p.id === persona.id);
    if (idx >= 0) {
      this.activeHeroIndex.set(idx);
      this.previewMoodReply(null);
      document.getElementById('hero-preview')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }

  cycleMood(): void {
    this.selectedMoodIndex.update((i) => (i + 1) % this.moods.length);
    this.previewMoodReply(null);
  }

  cycleStyle(): void {
    this.selectedStyleIndex.update((i) => (i + 1) % this.styles.length);
    this.previewMoodReply(null);
  }

  triggerPromptChip(chip: { label: string; userText: string; action: string; reply: string }): void {
    this.showTypedReply(chip.userText, chip.action, chip.reply);
  }

  setCategory(cat: (typeof CATEGORIES)[number]): void {
    this.activeCategory.set(cat);
  }

  toggleMarquee(): void {
    this.marqueePaused.update((paused) => !paused);
  }

  stepMemory(delta: number): void {
    const len = this.memoryVariants.length;
    this.memoryIndex.update((i) => (i + delta + len) % len);
  }

  selectSwatch(index: number): void {
    this.activeSwatchIndex.set(index);
  }

  openAppDestination(): string {
    return this.isLoggedIn() ? '/tabs/home' : '/login';
  }

  handleQuickStart(): void {
    const trimmed = this.quickEmail.trim();
    if (trimmed && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) {
      this.emailError = 'Please enter a valid email address or leave this blank.';
      return;
    }
    this.emailError = '';
    if (trimmed) {
      this.router.navigate(['/signup'], { queryParams: { email: trimmed } });
    } else {
      this.router.navigate([this.isLoggedIn() ? '/tabs/home' : '/signup']);
    }
  }

  private previewMoodReply(userLine: string | null): void {
    const persona = this.activeHeroPersona();
    const reply = persona.moodReplies[this.activeMood()][this.activeStyle()];
    this.showTypedReply(userLine, reply.action, reply.text);
  }

  private showTypedReply(userLine: string | null, action: string, text: string): void {
    this.clearTypingTimer();
    this.activeUserLine.set(userLine);
    const reduced =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    if (reduced || typeof window === 'undefined') {
      this.activeAction.set(action);
      this.activeDialogue.set(text);
      this.isTyping.set(false);
      return;
    }

    this.isTyping.set(true);
    this.typingTimerId = window.setTimeout(() => {
      this.activeAction.set(action);
      this.activeDialogue.set(text);
      this.replyAnimKey.update((k) => k + 1);
      this.isTyping.set(false);
      this.typingTimerId = null;
    }, 340);
  }

  private clearTypingTimer(): void {
    if (this.typingTimerId !== null && typeof window !== 'undefined') {
      window.clearTimeout(this.typingTimerId);
      this.typingTimerId = null;
    }
  }
}
