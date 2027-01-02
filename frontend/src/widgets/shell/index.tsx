"use client";
import Link from "next/link";
import {
  Compass,
  Map,
  Plus,
  Route,
  UserRound,
  ShieldCheck,
  Building2,
} from "lucide-react";
import { useSession } from "@/entities/session";
import { useFeatures } from "@/entities/features";
export function Header() {
  const { user, loading, authError } = useSession();
  const { features } = useFeatures();
  return (
    <>
      <header className="header">
        <Link href="/" className="brand">
          <Compass size={25} />
          <span>
            URBEX<span className="brand-light">FINDER</span>
            <small>АТЛАС ЗАБЫТЫХ МЕСТ</small>
          </span>
        </Link>
        <nav
          aria-busy={loading}
          style={{ visibility: loading ? "hidden" : "visible" }}
        >
          <Link href="/">
            <Map size={16} />
            Карта
          </Link>
          {features?.renovation && (
            <Link href="/renovation">
              <Building2 size={16} aria-hidden="true" />
              Выселенки
            </Link>
          )}
          {user && (
            <>
              <Link href="/routes">
                <Route size={16} aria-hidden="true" />
                Мои маршруты
              </Link>
              <Link href="/submit">
                <Plus size={16} />
                Добавить место
              </Link>
            </>
          )}
          {user && user.role !== "user" && (
            <Link href="/admin">
              <ShieldCheck size={16} />
              Управление
            </Link>
          )}
          <Link href={user ? "/account" : "/login"}>
            <UserRound size={16} />
            {user
              ? `${user.name}${user.username ? ` · @${user.username}` : ""}`
              : "Войти"}
          </Link>
        </nav>
      </header>
      {authError && (
        <p className="notice" role="alert">
          Не удалось войти через Telegram: {authError}
        </p>
      )}
    </>
  );
}
