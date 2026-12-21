import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';

@Component({
  selector: 'app-amour-logo',
  standalone: true,
  imports: [CommonModule],
  template: `
    <div
      class="logo-wrapper"
      [class.with-text]="showText"
      [style.max-width.px]="maxWidth || 340"
      [attr.aria-label]="showText ? 'Closi AI' : 'Closi AI emblem'"
    >
      <svg
        viewBox="-70 -70 442 382"
        [attr.width]="showText ? emblemWidth : (size || 120)"
        class="logo-svg"
        [class.animated]="animated"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
      >
        <!-- Top Left Bracket -->
        <path
          class="bracket-tl"
          d="M 202 6 L 197 1 L 194 0 L 109 0 L 105 1 L 102 3 L 56 50 L 3 106 L 0 116 L 0 170 L 2 175 L 6 179 L 8 180 L 53 180 L 57 178 L 60 175 L 62 170 L 62 127 L 64 124 L 64 122 L 117 68 L 125 65 L 150 65 L 155 63 L 190 28 L 201 16 L 203 12 Z"
          fill="#FFFFFF"
        />

        <!-- Center Node -->
        <path
          class="center-node"
          d="M 124 93 L 122 95 L 120 99 L 120 146 L 121 148 L 126 153 L 129 154 L 173 154 L 178 152 L 181 149 L 183 144 L 183 100 L 182 97 L 177 92 L 174 91 L 128 91 Z"
          fill="#FFFFFF"
        />

        <!-- Bottom Right Bracket -->
        <path
          class="bracket-br"
          d="M 301 71 L 297 67 L 293 65 L 251 65 L 248 66 L 241 72 L 240 76 L 240 120 L 237 126 L 187 177 L 180 180 L 154 180 L 146 183 L 103 226 L 101 231 L 101 234 L 103 238 L 108 242 L 196 242 L 202 239 L 299 141 L 302 134 L 302 74 Z"
          fill="#FFFFFF"
        />
      </svg>

      <!-- Typography: CLOSI AI -->
      @if (showText) {
        <span
          class="typography brand-wordmark"
          [class.animated]="animated"
          [style.font-size.px]="wordmarkFontSize"
        >CLOSI AI</span>
      }
    </div>
  `,
  styles: [`
    .logo-wrapper {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 100%;
    }
    .logo-wrapper.with-text {
      gap: 10px;
      width: auto;
    }
    .logo-svg {
      max-width: 100%;
      height: auto;
      overflow: visible;
      flex-shrink: 0;
    }
    .brand-wordmark {
      font-family: var(--font-brand);
      color: #FFFFFF;
      letter-spacing: 0.04em;
      line-height: 1;
      white-space: nowrap;
      user-select: none;
    }
    .logo-svg.animated .bracket-tl {
      animation: expandTL 1.4s cubic-bezier(0.16, 1, 0.3, 1) forwards;
    }
    .logo-svg.animated .bracket-br {
      animation: expandBR 1.4s cubic-bezier(0.16, 1, 0.3, 1) forwards;
    }
    .brand-wordmark.animated,
    .logo-svg.animated .center-node {
      animation: fadeIn 0.8s ease-out forwards;
    }

    @keyframes expandTL {
      0% {
        transform: translate(-14px, -14px);
        opacity: 0.2;
      }
      100% {
        transform: translate(0, 0);
        opacity: 1;
      }
    }

    @keyframes expandBR {
      0% {
        transform: translate(14px, 14px);
        opacity: 0.2;
      }
      100% {
        transform: translate(0, 0);
        opacity: 1;
      }
    }

    @keyframes fadeIn {
      0% { opacity: 0; }
      100% { opacity: 1; }
    }
  `]
})
export class AmourLogoComponent {
  @Input() size?: number;
  @Input() maxWidth?: number;
  @Input() showText = true;
  @Input() animated = true;

  get emblemWidth(): number {
    return Math.max(28, Math.round((this.size || 280) * 0.30));
  }

  get wordmarkFontSize(): number {
    return Math.max(18, Math.round((this.size || 280) * 0.145));
  }
}
