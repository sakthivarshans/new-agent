import React from "react";

type P = { className?: string };
const base = { width: 18, height: 18, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };

export const Plus = ({ className }: P) => (<svg {...base} className={className} aria-hidden><path d="M12 5v14M5 12h14" /></svg>);
export const Clip = ({ className }: P) => (<svg {...base} className={className} aria-hidden><path d="M21 11.5l-8.6 8.6a5.5 5.5 0 01-7.8-7.8l8.6-8.6a3.7 3.7 0 015.2 5.2l-8.6 8.6a1.8 1.8 0 01-2.6-2.6l7.9-7.9" /></svg>);
export const Send = ({ className }: P) => (<svg {...base} className={className} aria-hidden><path d="M12 19V5M5 12l7-7 7 7" /></svg>);
export const Trash = ({ className }: P) => (<svg {...base} className={className} aria-hidden><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3" /></svg>);
export const Gear = ({ className }: P) => (<svg {...base} className={className} aria-hidden><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z" /></svg>);
export const Menu = ({ className }: P) => (<svg {...base} className={className} aria-hidden><path d="M4 7h16M4 12h16M4 17h16" /></svg>);
export const X = ({ className }: P) => (<svg {...base} className={className} aria-hidden><path d="M6 6l12 12M18 6L6 18" /></svg>);
export const Download = ({ className }: P) => (<svg {...base} className={className} aria-hidden><path d="M12 4v11M7 11l5 5 5-5M5 20h14" /></svg>);
export const Check = ({ className }: P) => (<svg {...base} className={className} aria-hidden><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>);
export const FileIcon = ({ className }: P) => (<svg {...base} className={className} aria-hidden><path d="M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8zM14 3v5h5" /></svg>);
export const Logo = ({ className }: P) => (
  <svg width="26" height="26" viewBox="0 0 28 28" className={className} aria-hidden>
    <rect x="2" y="2" width="24" height="24" rx="6" fill="#1E5C58" />
    <path d="M8 9h12M8 14h12M8 19h7" stroke="#fff" strokeWidth="2" strokeLinecap="round" />
  </svg>
);
