import type { ReactNode } from 'react';

function Svg({ children, width = 2, round = true }: { children: ReactNode; width?: number; round?: boolean }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={width}
      strokeLinecap="round"
      strokeLinejoin={round ? 'round' : undefined}
      aria-hidden="true"
    >
      {children}
    </svg>
  );
}

export const HistoryIcon = () => (
  <Svg width={2.2}>
    <path d="M3 12a9 9 0 1 0 2.6-6.4M3 4v5h5M12 7.5V12l3 2" />
  </Svg>
);

export const ChevronIcon = () => (
  <Svg width={2.4}>
    <path d="M6 9l6 6 6-6" />
  </Svg>
);
export const UndoIcon = () => (
  <Svg width={2.2}>
    <path d="M9 14L4 9l5-5" />
    <path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H8" />
  </Svg>
);
export const CheckIcon = () => (
  <Svg width={3}>
    <path d="M5 12.5l4.5 4.5L19 7.5" />
  </Svg>
);
export const FolderIcon = () => (
  <Svg width={2}>
    <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
  </Svg>
);
export const CloseIcon = () => (
  <Svg width={2.4}>
    <path d="M6 6l12 12M18 6L6 18" />
  </Svg>
);
export const SearchIcon = () => (
  <Svg width={2.2}>
    <circle cx="11" cy="11" r="6.5" />
    <path d="M16 16l4.5 4.5" />
  </Svg>
);
export const RescanIcon = () => (
  <Svg width={2.4}>
    <path d="M21 12a9 9 0 1 1-2.6-6.3M21 3v6h-6" />
  </Svg>
);

/** 顶部导航 */
export const DashIcon = () => (
  <Svg>
    <path d="M3.5 13.5h6v7h-6zM13.5 3.5h7v17h-7z" />
  </Svg>
);
export const BoxIcon = () => (
  <Svg>
    <path d="M12 3.5l7.5 3.5v10L12 20.5 4.5 17v-10L12 3.5z" />
    <path d="M12 12.3L4.5 7M12 12.3l7.5-5.3M12 12.3V20.5" />
  </Svg>
);
export const BoxSolidIcon = () => (
  <Svg>
    <path d="M12 3.5l7.5 3.5v10L12 20.5 4.5 17v-10L12 3.5z" />
  </Svg>
);
export const ShieldCheckIcon = () => (
  <Svg>
    <path d="M12 3.5l7 2.8v5.2c0 4.4-3 7.6-7 9-4-1.4-7-4.6-7-9V6.3l7-2.8z" />
    <path d="M9 12.3l2.2 2.2L15.5 10" />
  </Svg>
);
export const ShieldIcon = () => (
  <Svg>
    <path d="M12 3.5l7 2.8v5.2c0 4.4-3 7.6-7 9-4-1.4-7-4.6-7-9V6.3l7-2.8z" />
  </Svg>
);
export const AlertIcon = () => (
  <Svg width={2.2}>
    <path d="M12 7v6M12 17v.2" />
  </Svg>
);
export const MoonIcon = ({ className }: { className?: string }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z" />
  </svg>
);
export const SunIcon = ({ className }: { className?: string }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" aria-hidden="true">
    <circle cx="12" cy="12" r="4.2" />
    <path d="M12 2.5v2.4M12 19.1v2.4M4.6 4.6l1.7 1.7M17.7 17.7l1.7 1.7M2.5 12h2.4M19.1 12h2.4M4.6 19.4l1.7-1.7M17.7 6.3l1.7-1.7" />
  </svg>
);
