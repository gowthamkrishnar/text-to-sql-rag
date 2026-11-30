"use client";

import React, { useState, useEffect } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { Sparkles, History, Settings, Info, BarChart2 } from 'lucide-react';
import { apiClient } from '@/services/api';

export default function Navbar() {
  const pathname = usePathname();
  const [isOnline, setIsOnline] = useState<boolean>(true);
  const [modelName, setModelName] = useState<string>('Google Gemini AI');

  useEffect(() => {
    const checkHealth = async () => {
      try {
        const res = await apiClient.get('/health');
        setIsOnline(res.data.database_connected ?? true);
        if (res.data.ai_model) {
          const raw = res.data.ai_model.split('/').pop() || 'Google Gemini AI';
          setModelName(raw);
        }
      } catch {
        setIsOnline(false);
      }
    };
    checkHealth();
  }, []);

  const navLinks = [
    { name: 'Workspace', href: '/', icon: Sparkles },
    { name: 'History', href: '/history', icon: History },
    { name: 'DB Schema', href: '/settings', icon: Settings },
    { name: 'Benchmarks', href: '/benchmarks', icon: BarChart2 },
    { name: 'About', href: '/about', icon: Info },
  ];

  return (
    <header className="sticky top-0 z-50 bg-paper border-b border-rule">
      <div className="max-w-7xl mx-auto px-4 lg:px-8 min-h-14 py-2 flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
        {/* Wordmark */}
        <Link href="/" className="flex items-baseline gap-2 rounded-[var(--radius-control)]">
          <span className="text-lg font-medium tracking-[-0.03em] text-ink">Text2SQL</span>
          <span className="hidden sm:inline text-sm text-muted">PostgreSQL with Google Gemini</span>
        </Link>

        {/* Navigation: icons on phones (own row), labels from md up */}
        <nav aria-label="Main" className="order-last w-full md:order-none md:w-auto">
          <ul className="flex items-center justify-between md:justify-start gap-1">
            {navLinks.map((link) => {
              const Icon = link.icon;
              const isActive = pathname === link.href;
              return (
                <li key={link.href}>
                  <Link
                    href={link.href}
                    aria-current={isActive ? 'page' : undefined}
                    className={`flex items-center gap-2 min-h-9 px-3 rounded-[var(--radius-control)] text-sm font-medium transition-colors duration-[var(--dur-short)] ${
                      isActive
                        ? 'bg-paper-2 text-ink shadow-[inset_0_-2px_0_var(--color-accent)]'
                        : 'text-muted hover:text-ink hover:bg-paper-2'
                    }`}
                  >
                    <Icon className="w-4 h-4 md:hidden" aria-hidden="true" />
                    <span className="sr-only md:not-sr-only">{link.name}</span>
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>

        {/* Instrument status */}
        <div className="flex items-center gap-2">
          <span className="hidden lg:inline-flex chip chip--instrument measured" translate="no">
            {modelName}
          </span>
          <span className={`chip ${isOnline ? 'chip--ok' : 'chip--bad'}`}>
            {isOnline ? 'Database connected' : 'Database offline'}
          </span>
        </div>
      </div>
    </header>
  );
}
