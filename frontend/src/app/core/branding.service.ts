import { DOCUMENT } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { Title } from '@angular/platform-browser';
import { firstValueFrom } from 'rxjs';

export interface PortalBranding {
  portal_name: string;
  portal_subtitle: string;
  apply_ai_button_label?: string;
  logo_url: string;
  favicon_url: string;
  portal_mode: 'DEMO' | 'REAL';
  show_demo_accounts: boolean;
  demo_debug_enabled?: boolean;
  public_debug_active?: boolean;
  demo_debug_note?: string;
  ai_photo_check_enabled?: boolean;
  ai_photo_strict_block?: boolean;
  ai_photo_provider?: string;
  running_year?: number;
  academic_year?: string;
}

@Injectable({ providedIn: 'root' })
export class BrandingService {
  private http = inject(HttpClient);
  private doc = inject(DOCUMENT);
  private title = inject(Title);

  readonly branding = signal<PortalBranding>({
    portal_name: "Jain's Student OTR & Admission Portal",
    portal_subtitle: 'Easy 10th & 12th Form Portal | AI Forward Software Engineer - Rohit Jain',
    apply_ai_button_label: 'Apply with Sathi',
    logo_url: 'portal-logo.svg',
    favicon_url: 'favicon.svg',
    portal_mode: 'DEMO',
    show_demo_accounts: true,
    demo_debug_enabled: true,
    public_debug_active: true,
    demo_debug_note:
      'The main purpose of below is showing the power and flow and time etc. things as Sr. Software Developer to clients for demo',
    ai_photo_check_enabled: true,
    ai_photo_strict_block: false,
    ai_photo_provider: 'AUTO',
    running_year: 2027,
    academic_year: '2027-2028',
  });

  readonly isDemoDebugActive = computed(() => {
    const b = this.branding();
    return b.portal_mode === 'DEMO' && (b.demo_debug_enabled ?? true) && (b.public_debug_active ?? true);
  });

  async loadBranding(): Promise<void> {
    try {
      const data = await firstValueFrom(this.http.get<PortalBranding>('/api/v1/masters/branding'));
      this.branding.set(data);
      this.applyBrandingToDocument(data);
    } catch {
      this.applyBrandingToDocument(this.branding());
    }
  }

  applyBrandingToDocument(data: PortalBranding): void {
    this.title.setTitle(`${data.portal_name} | AI Forward Software Engineer - Rohit Jain`);
    const favUrl = data.favicon_url || 'favicon.svg';
    let linkEl = this.doc.querySelector<HTMLLinkElement>("link[rel*='icon']");
    if (!linkEl) {
      linkEl = this.doc.createElement('link');
      linkEl.rel = 'icon';
      this.doc.head.appendChild(linkEl);
    }
    if (favUrl.startsWith('data:image/svg+xml') || favUrl.toLowerCase().endsWith('.svg')) {
      linkEl.type = 'image/svg+xml';
    } else if (favUrl.startsWith('data:image/png') || favUrl.toLowerCase().endsWith('.png')) {
      linkEl.type = 'image/png';
    } else if (favUrl.startsWith('data:image/x-icon') || favUrl.toLowerCase().endsWith('.ico')) {
      linkEl.type = 'image/x-icon';
    } else {
      linkEl.removeAttribute('type');
    }
    linkEl.href = favUrl;
  }
}
