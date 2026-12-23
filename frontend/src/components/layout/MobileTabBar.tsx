"use client";

import Link from "next/link";
import { useState } from "react";
import { Heart, Menu, MessageSquare, Plane, Search, User as UserIcon, type LucideIcon } from "lucide-react";
import { useAuth } from "@/hooks/useAuth";
import { usePath } from "@/hooks/usePath";
import { Modal } from "@/components/ui/Modal";
import { useAuthModal } from "./AuthModal";
import { MenuItems } from "./UserMenu";

interface Tab {
  label: string;
  Icon: LucideIcon;
  href?: string;
  onClick?: () => void; // instead of href
}

export function MobileTabBar() {
  const pathname = usePath();
  const { user } = useAuth();
  const authModal = useAuthModal();
  const [menuOpen, setMenuOpen] = useState(false);
  const openMenu = () => setMenuOpen(true);

  const tabs: Tab[] = user
    ? [
        { label: "Explore", Icon: Search, href: "/" },
        { label: "Wishlists", Icon: Heart, href: "/wishlists" },
        { label: "Trips", Icon: Plane, href: "/trips" },
        { label: "Messages", Icon: MessageSquare, href: "/coming-soon/messages" },
        { label: "Profile", Icon: UserIcon, onClick: openMenu },
      ]
    : [
        { label: "Explore", Icon: Search, href: "/" },
        { label: "Wishlists", Icon: Heart, href: "/wishlists" },
        { label: "Log in", Icon: UserIcon, onClick: () => authModal.open() },
        { label: "Menu", Icon: Menu, onClick: openMenu },
      ];

  if (pathname.startsWith("/hosting") || pathname.startsWith("/become-a-host") || pathname.startsWith("/rooms/") || pathname.startsWith("/book/")) return null; // the booking bar / checkout take the bottom of the screen

  return (
    <nav
      aria-label="Main"
      className="fixed inset-x-0 bottom-0 z-40 flex h-16 items-center justify-around border-t border-bebe bg-surface md:hidden"
    >
      {tabs.map(({ label, Icon, href, onClick }) => {
        const active = href !== undefined && (href === "/" ? pathname === "/" : pathname.startsWith(href));
        const cls = `flex flex-1 flex-col items-center gap-1 py-2 text-[10px] font-medium ${
          active ? "text-rausch" : "text-secondary"
        }`;
        const inner = (
          <>
            <Icon size={24} strokeWidth={1.75} />
            {label}
          </>
        );
        return href ? (
          <Link key={label} href={href} className={cls} aria-current={active ? "page" : undefined}>
            {inner}
          </Link>
        ) : (
          <button key={label} type="button" className={cls} onClick={onClick}>
            {inner}
          </button>
        );
      })}
      <Modal open={menuOpen} onClose={() => setMenuOpen(false)} title={user ? "Profile" : "Menu"}>
        <div role="menu" className="py-2">
          <MenuItems onClose={() => setMenuOpen(false)} />
        </div>
      </Modal>
    </nav>
  );
}
