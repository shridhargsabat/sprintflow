import type * as React from 'react';
import type { RefObject } from 'react';
import { useRef, useState } from 'react';
import {
  Database,
  Download,
  FileText,
  Hash,
  Kanban,
  Layers,
  LayoutGrid,
  ListChecks,
  LogOut,
  Moon,
  MoreVertical,
  Plus,
  ShieldCheck,
  Sun,
  Tags,
  Upload,
  User,
  Users,
} from 'lucide-react';
import { GLASS_MENU, GLASS_PANEL, GLASS_PILL } from '../constants';
import { getInitials } from '../utils/format';
import { GlassTooltip } from './GlassTooltip';
import { NotificationsBell } from './NotificationsBell';
import { useAuth } from '../auth/AuthContext';
import { usePermissions } from '../auth/usePermissions';
import { useEscapeKey } from '../hooks/useEscapeKey';
import type { ViewId } from '../types';

export interface HeaderProps {
  activeView: ViewId;
  onSelectView: (v: ViewId) => void;
  darkMode: boolean;
  onToggleDark: () => void;
  menuOpen: boolean;
  onOpenMenu: () => void;
  onCloseMenu: () => void;
  onOpenTeam: () => void;
  onOpenUsers: () => void;
  onOpenTags: () => void;
  onOpenPointsScale: () => void;
  onNewTask: () => void;
  onExportJson: () => void;
  onImportJson: (e: React.ChangeEvent<HTMLInputElement>) => void;
  fileInputRef: RefObject<HTMLInputElement | null>;
  onOpenTask?: (taskId: string) => void;
}

export default function Header({
  activeView,
  onSelectView,
  darkMode,
  onToggleDark,
  menuOpen,
  onOpenMenu,
  onCloseMenu,
  onOpenTeam,
  onOpenUsers,
  onOpenTags,
  onOpenPointsScale,
  onNewTask,
  onExportJson,
  onImportJson,
  fileInputRef,
  onOpenTask,
}: HeaderProps) {
  const userTriggerRef = useRef<HTMLButtonElement>(null);
  const dataTriggerRef = useRef<HTMLButtonElement>(null);
  useEscapeKey(() => { onCloseMenu(); dataTriggerRef.current?.focus(); }, menuOpen);
  const { user, logout } = useAuth();
  const { can } = usePermissions();
  const isAdmin = can('team.manage');
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  useEscapeKey(() => { setUserMenuOpen(false); userTriggerRef.current?.focus(); }, userMenuOpen);
  return (
    <>
      {/* Ambient Mesh Wallpaper */}
      <div className="fixed inset-0 -z-10 pointer-events-none overflow-hidden bg-[#f3f5fa] dark:bg-[#050814] transition-colors duration-500">
        <div className="lg-orb-a absolute -top-32 -left-24 w-[520px] h-[520px] rounded-full bg-sky-300/60 dark:bg-blue-600/25 blur-[110px]" />
        <div className="lg-orb-b absolute top-16 right-[-80px] w-[480px] h-[480px] rounded-full bg-violet-300/60 dark:bg-indigo-600/25 blur-[120px]" />
        <div className="lg-orb-c absolute bottom-[-120px] left-1/3 w-[540px] h-[420px] rounded-full bg-rose-200/70 dark:bg-cyan-500/15 blur-[120px]" />
        <div className="lg-orb-d absolute top-1/2 -left-20 w-[340px] h-[340px] rounded-full bg-indigo-200/40 dark:bg-fuchsia-600/15 blur-[110px]" />
      </div>

      {/* Floating Header */}
      <div className="sticky top-0 z-30 mwg-sticky-safe">
        <header className={`lg-enter relative z-10 max-w-[1440px] mx-auto rounded-full px-3 sm:px-5 h-16 flex items-center justify-between gap-2 sm:gap-3 ${GLASS_PANEL}`}>
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-10 h-10 rounded-full bg-gradient-to-br from-sky-400 via-blue-500 to-indigo-600 text-white flex items-center justify-center shadow-[0_6px_20px_-4px_rgba(37,99,235,0.55),inset_0_1px_1px_rgba(255,255,255,0.6)] shrink-0">
              <Layers className="w-5 h-5" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h1 className="text-base font-semibold tracking-tight truncate">SprintFlow</h1>
                <span className="hidden md:inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-400/30 whitespace-nowrap">
                  <Database className="w-3 h-3" /> SQLite Live
                </span>
              </div>
              <p className="text-[11px] text-slate-600 dark:text-slate-400 truncate hidden md:block">
                Sprint Dashboard, Kanban &amp; Backlog
              </p>
            </div>
          </div>

          <nav aria-label="Main views" className="hidden lg:flex items-center bg-slate-900/[0.05] dark:bg-white/[0.06] p-1 rounded-full border border-white/60 dark:border-white/10">
            {[
              { id: 'dashboard', label: 'Dashboard', icon: LayoutGrid },
              { id: 'kanban', label: 'Kanban', icon: Kanban },
              { id: 'backlog', label: 'Backlog & Schedule', short: 'Backlog', icon: ListChecks },
              { id: 'mywork', label: 'My Work', icon: User },
              { id: 'reports', label: 'Reports', icon: FileText }
            ].map(tab => {
              const Icon = tab.icon;
              const active = activeView === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => onSelectView(tab.id as ViewId)}
                  aria-current={active ? 'page' : undefined}
                  className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs sm:text-sm transition-all duration-200 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50 ${
                    active
                      ? 'font-semibold bg-white/90 dark:bg-white/20 text-blue-600 dark:text-white shadow-sm'
                      : 'font-medium text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  {tab.short ? (
                    <>
                      <span className="hidden sm:inline">{tab.label}</span>
                      <span className="sm:hidden">{tab.short}</span>
                    </>
                  ) : (
                    <span>{tab.label}</span>
                  )}
                </button>
              );
            })}
          </nav>

          <div className="flex items-center gap-2 shrink-0">
            {user && (
              <div className="relative hidden md:block">
                <GlassTooltip label={`${user.email} · ${user.role}`} position="bottom" hide={userMenuOpen}>
                  <button
                    ref={userTriggerRef}
                    type="button"
                    onClick={() => { onCloseMenu(); setUserMenuOpen(o => !o); }}
                    aria-label="User menu"
                    aria-haspopup="menu"
                    aria-expanded={userMenuOpen}
                    aria-controls="user-menu"
                    className={`inline-flex items-center gap-2 pl-1 pr-1 lg:pr-3 py-1 rounded-full text-xs font-medium ${GLASS_PILL}`}
                  >
                    <span className="w-7 h-7 pointer-coarse:w-9 pointer-coarse:h-9 rounded-full bg-gradient-to-br from-sky-400 to-indigo-500 text-white text-[10px] font-bold flex items-center justify-center shrink-0">
                      {getInitials(user.name)}
                    </span>
                    <span className="hidden lg:inline max-w-24 truncate">{user.name}</span>
                  </button>
                </GlassTooltip>
                {userMenuOpen && (
                  <div id="user-menu" role="menu" aria-label="User menu" className={`lg-dropdown absolute right-0 mt-2.5 w-60 rounded-3xl py-2 z-40 ${GLASS_MENU}`}>
                    <div className="px-4 py-2.5 flex items-center gap-2.5">
                      <span className="w-9 h-9 rounded-full bg-gradient-to-br from-sky-400 to-indigo-500 text-white text-xs font-bold flex items-center justify-center shrink-0">
                        {getInitials(user.name)}
                      </span>
                      <span className="min-w-0">
                        <span className="block text-xs font-semibold truncate">{user.name}</span>
                        <span className="block text-[11px] text-slate-500 truncate">{user.email}</span>
                      </span>
                      <span className="ml-auto shrink-0 px-2 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-wide border bg-blue-500/15 text-blue-700 dark:text-blue-200 border-blue-400/30">
                        {user.role}
                      </span>
                    </div>
                    <div className="my-1.5 mx-3 border-t border-slate-900/10 dark:border-white/10" />
                    {isAdmin && (
                      <button type="button" onClick={() => { setUserMenuOpen(false); onOpenUsers(); }} className="w-full px-4 py-2 text-left text-xs font-medium dark:[text-shadow:0_1px_2px_rgba(0,0,0,0.6)] hover:bg-slate-900/5 dark:hover:bg-white/10 flex items-center gap-2.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50">
                        <ShieldCheck className="w-3.5 h-3.5" /> Manage Users
                      </button>
                    )}
                    {isAdmin && (
                      <button type="button" onClick={() => { setUserMenuOpen(false); onOpenPointsScale(); }} className="w-full px-4 py-2 text-left text-xs font-medium dark:[text-shadow:0_1px_2px_rgba(0,0,0,0.6)] hover:bg-slate-900/5 dark:hover:bg-white/10 flex items-center gap-2.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50">
                        <Hash className="w-3.5 h-3.5" /> Points Scale
                      </button>
                    )}
                    <button type="button" onClick={() => { setUserMenuOpen(false); onOpenTags(); }} className="w-full px-4 py-2 text-left text-xs font-medium dark:[text-shadow:0_1px_2px_rgba(0,0,0,0.6)] hover:bg-slate-900/5 dark:hover:bg-white/10 flex items-center gap-2.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50">
                      <Tags className="w-3.5 h-3.5" /> Manage Tags
                    </button>
                    <button type="button" onClick={() => { setUserMenuOpen(false); logout(); }} title={`Sign out ${user.email}`} className="w-full px-4 py-2 text-left text-xs font-medium dark:[text-shadow:0_1px_2px_rgba(0,0,0,0.6)] hover:bg-slate-900/5 dark:hover:bg-white/10 flex items-center gap-2.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50">
                      <LogOut className="w-3.5 h-3.5" /> Sign Out
                    </button>
                  </div>
                )}
              </div>
            )}
            <NotificationsBell onOpenTask={onOpenTask} />
            <GlassTooltip label="Manage team" position="bottom" className="hidden lg:inline-flex">
              <button
                type="button"
                onClick={() => onOpenTeam()}
                className={`hidden lg:inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full text-xs font-medium ${GLASS_PILL}`}
              >
                <Users className="w-3.5 h-3.5" />
                <span>Team</span>
              </button>
            </GlassTooltip>

            <div className="relative">
              <GlassTooltip label="Data options: export, import, reset" position="bottom" hide={menuOpen}>
                <button
                  ref={dataTriggerRef}
                  type="button"
                  onClick={() => { setUserMenuOpen(false); onOpenMenu(); }}
                  aria-label="Data options"
                  aria-haspopup="menu"
                  aria-expanded={menuOpen}
                  aria-controls="data-menu"
                  className={`inline-flex items-center justify-center w-9 h-9 pointer-coarse:w-11 pointer-coarse:h-11 rounded-full ${GLASS_PILL}`}
                >
                  <MoreVertical className="w-4 h-4" />
                </button>
              </GlassTooltip>
              {menuOpen && (
                <div id="data-menu" role="menu" aria-label="Data options" className={`lg-dropdown absolute right-0 mt-2.5 w-52 rounded-3xl py-2 z-40 ${GLASS_MENU}`}>
                  <button type="button" onClick={() => { onCloseMenu(); onOpenTeam(); }} className="lg:hidden w-full px-4 py-2 text-left text-xs font-medium dark:[text-shadow:0_1px_2px_rgba(0,0,0,0.6)] hover:bg-slate-900/5 dark:hover:bg-white/10 flex items-center gap-2.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50">
                    <Users className="w-3.5 h-3.5" /> Manage Team
                  </button>
                  <button type="button" onClick={onExportJson} className="w-full px-4 py-2 text-left text-xs font-medium dark:[text-shadow:0_1px_2px_rgba(0,0,0,0.6)] hover:bg-slate-900/5 dark:hover:bg-white/10 flex items-center gap-2.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50">
                    <Download className="w-3.5 h-3.5" /> Export JSON
                  </button>
                  <button type="button" onClick={() => fileInputRef.current && fileInputRef.current.click()} className="w-full px-4 py-2 text-left text-xs font-medium dark:[text-shadow:0_1px_2px_rgba(0,0,0,0.6)] hover:bg-slate-900/5 dark:hover:bg-white/10 flex items-center gap-2.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50">
                    <Upload className="w-3.5 h-3.5" /> Import JSON
                  </button>
                  <div className="md:hidden my-1.5 mx-3 border-t border-slate-900/10 dark:border-white/10" />
                  {isAdmin && (
                    <button type="button" onClick={() => { onCloseMenu(); onOpenUsers(); }} className="md:hidden w-full px-4 py-2 text-left text-xs font-medium dark:[text-shadow:0_1px_2px_rgba(0,0,0,0.6)] hover:bg-slate-900/5 dark:hover:bg-white/10 flex items-center gap-2.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50">
                      <ShieldCheck className="w-3.5 h-3.5" /> Manage Users
                    </button>
                  )}
                  {isAdmin && (
                    <button type="button" onClick={() => { onCloseMenu(); onOpenPointsScale(); }} className="md:hidden w-full px-4 py-2 text-left text-xs font-medium dark:[text-shadow:0_1px_2px_rgba(0,0,0,0.6)] hover:bg-slate-900/5 dark:hover:bg-white/10 flex items-center gap-2.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50">
                      <Hash className="w-3.5 h-3.5" /> Points Scale
                    </button>
                  )}
                  <button type="button" onClick={() => { onCloseMenu(); onOpenTags(); }} className="md:hidden w-full px-4 py-2 text-left text-xs font-medium dark:[text-shadow:0_1px_2px_rgba(0,0,0,0.6)] hover:bg-slate-900/5 dark:hover:bg-white/10 flex items-center gap-2.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50">
                    <Tags className="w-3.5 h-3.5" /> Manage Tags
                  </button>
                  <button type="button" onClick={() => { onCloseMenu(); logout(); }} className="md:hidden w-full px-4 py-2 text-left text-xs font-medium dark:[text-shadow:0_1px_2px_rgba(0,0,0,0.6)] hover:bg-slate-900/5 dark:hover:bg-white/10 flex items-center gap-2.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50">
                    <LogOut className="w-3.5 h-3.5" /> Sign Out
                  </button>
                </div>
              )}
              <input ref={fileInputRef} type="file" accept=".json" onChange={onImportJson} className="hidden" />
            </div>

            <GlassTooltip label={darkMode ? 'Switch to light mode' : 'Switch to dark mode'} position="bottom">
              <button type="button" onClick={() => onToggleDark()} aria-label="Toggle dark mode" className={`inline-flex items-center justify-center w-9 h-9 pointer-coarse:w-11 pointer-coarse:h-11 rounded-full ${GLASS_PILL}`}>
                {darkMode ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
              </button>
            </GlassTooltip>

            <button
              type="button"
              onClick={() => onNewTask()}
              aria-label="New task"
              className="inline-flex items-center justify-center gap-1.5 px-4 max-sm:w-11 max-sm:px-0 py-2 pointer-coarse:min-h-[44px] rounded-full text-xs sm:text-sm font-semibold bg-gradient-to-b from-[#0a84ff] to-[#0066dc] text-white shadow-[0_6px_20px_-4px_rgba(0,122,255,0.55),inset_0_1px_0_rgba(255,255,255,0.45)]"
            >
              <Plus className="w-4 h-4 shrink-0" />
              <span className="hidden sm:inline">New Task</span>
            </button>
          </div>
        </header>

        {/* View nav strip: below lg the in-bar nav collapses into this thumb-reachable row */}
        <nav aria-label="Views — scroll for more" className={`lg:hidden max-w-[1440px] mx-auto mt-2 rounded-full px-2 py-1.5 flex items-center gap-1 overflow-x-auto mwg-tab-fade [scrollbar-width:none] [&::-webkit-scrollbar]:hidden ${GLASS_PANEL}`}>
          {[
            { id: 'dashboard', label: 'Dashboard', icon: LayoutGrid },
            { id: 'kanban', label: 'Kanban', icon: Kanban },
            { id: 'backlog', label: 'Backlog', icon: ListChecks },
            { id: 'mywork', label: 'My Work', icon: User },
            { id: 'reports', label: 'Reports', icon: FileText }
          ].map(tab => {
            const Icon = tab.icon;
            const active = activeView === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => onSelectView(tab.id as ViewId)}
                aria-current={active ? 'page' : undefined}
                className={`flex-1 flex items-center justify-center gap-0.5 px-1 min-h-[44px] rounded-full text-xs whitespace-nowrap transition-all duration-200 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50 ${
                  active
                    ? 'font-semibold bg-white/90 dark:bg-white/20 text-blue-600 dark:text-white shadow-sm'
                    : 'font-medium text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                }`}
              >
                <Icon className="w-3.5 h-3.5 shrink-0" />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </nav>
      </div>
    </>
  );
}
