import { useEffect, useState } from 'react';
import type React from 'react';
import { Pencil, ShieldCheck, Trash2, Unlink } from 'lucide-react';
import { Badge } from '@astryxdesign/core/Badge';
import { Button } from '@astryxdesign/core/Button';
import { Selector } from '@astryxdesign/core/Selector';
import { TextInput } from '@astryxdesign/core/TextInput';
import { GLASS_SUBCARD } from '../constants';
import { getInitials } from '../utils/format';
import { api } from '../api';
import type { ManagedUser, Role, UpdateUserPayload } from '../api';
import type { TeamMember } from '../types';
import ConfirmDialog from './ConfirmDialog';
import { Modal, MODAL_HEADER_CLASS } from './Modal';
import { ErrorBanner } from './ErrorBanner';
import { useAuth } from '../auth/AuthContext';

const ROLES: Role[] = ['admin', 'lead', 'member', 'viewer'];

const ROLE_BADGE_VARIANT: Record<Role, 'error' | 'info' | 'success' | 'neutral'> = {
  admin: 'error',
  lead: 'info',
  member: 'success',
  viewer: 'neutral'
};

/** Admin-only login-user management. Self-contained: fetches + mutates via api. */
export function UsersModal({ onClose }: { onClose: () => void }): React.JSX.Element {
  const { user: me } = useAuth();
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [team, setTeam] = useState<TeamMember[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [query, setQuery] = useState('');
  const [pendingDelete, setPendingDelete] = useState<ManagedUser | null>(null);
  const [pendingUnlink, setPendingUnlink] = useState<TeamMember | null>(null);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<Role>('member');
  const [memberId, setMemberId] = useState<string>('');
  const [saving, setSaving] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [eName, setEName] = useState('');
  const [eEmail, setEEmail] = useState('');
  const [ePassword, setEPassword] = useState('');
  const [eRole, setERole] = useState<Role>('member');
  const [eSaving, setESaving] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api.listUsers()
      .then(u => { if (!cancelled) setUsers(u); })
      .catch(e => {
        if (!cancelled) {
          setLoadFailed(true);
          setError(e instanceof Error ? e.message : 'Failed to load users');
        }
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    api.getTeam()
      .then(t => { if (!cancelled) setTeam(t); })
      .catch(() => { /* link chips unavailable; linking still works from Team modal */ });
    return () => { cancelled = true; };
  }, []);

  const handleCreate = (e: React.FormEvent): void => {
    e.preventDefault();
    // Astryx TextInput sets aria-required only (no native validation), so the
    // native required/minLength guards are enforced here instead.
    if (name.trim() === '' || email.trim() === '') {
      setError('Name and email are required');
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setError('Enter a valid email address');
      return;
    }
    if (password.length < 8) {
      setError('Password must be at least 8 characters');
      return;
    }
    setSaving(true);
    setError(null);
    api.createUser({ name: name.trim(), email: email.trim(), password, role })
      .then(async u => {
        if (memberId !== '') {
          const tm = team.find(t => t.id === memberId);
          if (tm) {
            try {
              const updated = await api.updateMember(tm.id, { name: tm.name, role: tm.role, color: tm.color, userId: u.id });
              setTeam(prev => prev.map(t => (t.id === tm.id ? updated : t)));
            } catch (err) {
              setError(err instanceof Error ? `User created, but link failed: ${err.message}` : 'User created, but link failed');
            }
          }
        }
        setUsers(prev => [...prev, u]);
        setName(''); setEmail(''); setPassword(''); setRole('member'); setMemberId('');
      })
      .catch(err => setError(err instanceof Error ? err.message : 'Failed to create user'))
      .finally(() => setSaving(false));
  };

  const handleDelete = (id: number): void => {
    setError(null);
    api.deleteUser(id)
      .then(() => setUsers(prev => prev.filter(u => u.id !== id)))
      .catch(err => setError(err instanceof Error ? err.message : 'Failed to delete user'));
  };

  const handleUnlink = (tm: TeamMember): void => {
    setError(null);
    api.updateMember(tm.id, { name: tm.name, role: tm.role, color: tm.color, userId: null })
      .then(updated => setTeam(prev => prev.map(t => (t.id === tm.id ? updated : t))))
      .catch(err => setError(err instanceof Error ? err.message : 'Failed to unlink member'));
  };

  const confirmDelete = (): void => {
    const target = pendingDelete;
    setPendingDelete(null);
    if (target) handleDelete(target.id);
  };

  const confirmUnlink = (): void => {
    const target = pendingUnlink;
    setPendingUnlink(null);
    if (target) handleUnlink(target);
  };

  const q = query.trim().toLowerCase();
  const filtered = q === ''
    ? users
    : users.filter(u =>
        u.name.toLowerCase().includes(q) ||
        u.email.toLowerCase().includes(q) ||
        u.role.toLowerCase().includes(q)
      );

  const startEdit = (u: ManagedUser): void => {
    setEditingId(u.id);
    setEName(u.name);
    setEEmail(u.email);
    setEPassword('');
    setERole(u.role);
    setError(null);
  };

  const handleSaveEdit = (u: ManagedUser): void => {
    const isSelf = me != null && String(me.id) === String(u.id);
    if (ePassword.trim() !== '' && ePassword.length < 8) {
      setError('Password must be at least 8 characters');
      return;
    }
    if (eEmail.trim() !== '' && eEmail.trim().toLowerCase() !== u.email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(eEmail.trim())) {
      setError('Enter a valid email address');
      return;
    }
    const patch: UpdateUserPayload = {};
    if (eName.trim() !== '' && eName.trim() !== u.name) patch.name = eName.trim();
    if (eEmail.trim() !== '' && eEmail.trim().toLowerCase() !== u.email) patch.email = eEmail.trim();
    if (ePassword.trim() !== '') patch.password = ePassword;
    if (!isSelf && eRole !== u.role) patch.role = eRole;
    if (Object.keys(patch).length === 0) { setEditingId(null); return; }
    setESaving(true);
    setError(null);
    api.updateUser(u.id, patch)
      .then(updated => {
        setUsers(prev => prev.map(x => (x.id === u.id ? updated : x)));
        setEditingId(null);
      })
      .catch(err => setError(err instanceof Error ? err.message : 'Failed to update user'))
      .finally(() => setESaving(false));
  };

  const linkOptions = team.filter(t => t.userId == null).map(t => ({ value: t.id, label: `${t.name} (${t.role})` }));

  return (
    <Modal
      onClose={onClose}
      labelledBy="users-modal-title"
      maxWidth="max-w-md"
      panelLayout="flex flex-col md:block max-h-[90dvh] md:max-h-none"
      headerClassName={`${MODAL_HEADER_CLASS} shrink-0`}
      bodyClassName="p-6 space-y-4 md:overflow-visible min-h-0"
      bodyMaxH={null}
      title={
        <div>
          <h3 id="users-modal-title" className="text-base font-semibold flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-blue-500" /> Manage Users
          </h3>
          <p className="text-[11px] text-slate-600 dark:text-slate-400">Login accounts &amp; roles (admin only)</p>
        </div>
      }
      after={
        <>
          <ConfirmDialog
            open={pendingDelete !== null}
            title="Delete user"
            message={pendingDelete ? `Delete login ${pendingDelete.name} ${pendingDelete.email}?` : ''}
            confirmLabel="Delete"
            danger
            onConfirm={confirmDelete}
            onCancel={() => setPendingDelete(null)}
          />
          <ConfirmDialog
            open={pendingUnlink !== null}
            title="Unlink member"
            message="Unlink member from login?"
            confirmLabel="Unlink"
            onConfirm={confirmUnlink}
            onCancel={() => setPendingUnlink(null)}
          />
        </>
      }
    >
      {error && (
        <ErrorBanner>{error}</ErrorBanner>
      )}
          <div className="flex items-center gap-2">
            <div className="flex-1 min-w-0">
              <TextInput
                label="Search users"
                isLabelHidden
                type="search"
                size="sm"
                value={query}
                onChange={setQuery}
                placeholder="Search name, email, or role…"
              />
            </div>
            <span className="text-[11px] text-slate-500 shrink-0" aria-live="polite">
              {filtered.length} of {users.length}
            </span>
          </div>
          <div className="space-y-2.5 max-h-56 overflow-y-auto scroll-slim pr-1">
            {loading && <div className="text-xs text-slate-500 py-4 text-center">Loading users…</div>}
            {!loading && users.length === 0 && !loadFailed && (
              <div className="text-xs text-slate-500 py-4 text-center">No users yet</div>
            )}
            {!loading && users.length === 0 && loadFailed && (
              <div className="text-xs text-slate-500 py-4 text-center">Cannot load users — insufficient permission</div>
            )}
            {!loading && users.length > 0 && filtered.length === 0 && (
              <div className="text-xs text-slate-500 py-4 text-center">No matching users</div>
            )}
            {filtered.map(u => {
              const isSelf = me != null && String(me.id) === String(u.id);
              if (editingId === u.id) {
                return (
                  <div key={u.id} className={`p-2.5 rounded-2xl space-y-2 ${GLASS_SUBCARD}`}>
                    <div className="flex gap-2">
                      <div className="flex-1 min-w-0">
                        <TextInput
                          label={`Full name for ${u.email}`}
                          isLabelHidden
                          size="sm"
                          value={eName}
                          onChange={setEName}
                          placeholder="Full name"
                          isDisabled={eSaving}
                        />
                      </div>
                      {!isSelf ? (
                        <div className="w-32 md:w-28 shrink-0">
                          <Selector
                            label={`Role for ${u.email}`}
                            isLabelHidden
                            size="sm"
                            options={ROLES}
                            value={eRole}
                            onChange={(v: string | null) => { if (v !== null) setERole(v as Role); }}
                            isDisabled={eSaving}
                          />
                        </div>
                      ) : (
                        <div className="self-center">
                          <Badge variant={ROLE_BADGE_VARIANT[u.role]} label={u.role} />
                        </div>
                      )}
                    </div>
                    <div className="flex gap-2">
                      <div className="flex-1 min-w-0">
                        <TextInput
                          label={`Email for ${u.email}`}
                          isLabelHidden
                          type="email"
                          size="sm"
                          value={eEmail}
                          onChange={setEEmail}
                          placeholder="Email"
                          isDisabled={eSaving}
                        />
                      </div>
                      <div className="w-36 shrink-0">
                        <TextInput
                          label={`New password for ${u.email} (blank keeps current)`}
                          isLabelHidden
                          type="password"
                          size="sm"
                          value={ePassword}
                          onChange={setEPassword}
                          placeholder="New pw (blank=keep)"
                          isDisabled={eSaving}
                        />
                      </div>
                    </div>
                    <div className="flex gap-2 justify-end">
                      <Button
                        label="Cancel"
                        variant="ghost"
                        size="sm"
                        onClick={() => setEditingId(null)}
                        isDisabled={eSaving}
                        className="pointer-coarse:min-h-[44px]"
                      />
                      <Button
                        label="Save"
                        variant="primary"
                        size="sm"
                        onClick={() => handleSaveEdit(u)}
                        isLoading={eSaving}
                        className="pointer-coarse:min-h-[44px]"
                      />
                    </div>
                  </div>
                );
              }
              return (
              <div key={u.id} className={`flex items-center gap-2.5 p-2 rounded-2xl ${GLASS_SUBCARD}`}>
                <span className="w-8 h-8 rounded-full bg-gradient-to-br from-sky-400 to-indigo-500 text-white text-xs font-bold flex items-center justify-center shrink-0">
                  {getInitials(u.name)}
                </span>
                <span className="flex-1 min-w-0">
                  <span className="block text-xs font-semibold truncate">
                    {u.name}
                    {isSelf && <span className="ml-1.5 font-normal text-slate-500">(you)</span>}
                  </span>
                  <span className="block text-[11px] text-slate-500 truncate">{u.email}</span>
                  {(() => {
                    const tm = team.find(t => t.userId === u.id);
                    if (!tm) return null;
                    return (
                      <span className="mt-0.5 inline-flex items-center gap-1 px-1.5 py-px rounded-full text-[10px] font-medium bg-blue-500/10 text-blue-700 dark:text-blue-200 border border-blue-400/25">
                        {tm.name}
                        <button type="button" onClick={() => setPendingUnlink(tm)} title={`Unlink ${tm.name}`} aria-label={`Unlink ${tm.name}`} className="hover:text-rose-600 min-w-[32px] min-h-[32px] md:min-w-0 md:min-h-0 inline-flex items-center justify-center -my-1">
                          <Unlink className="w-3 h-3" />
                        </button>
                      </span>
                    );
                  })()}
                </span>
                <Badge variant={ROLE_BADGE_VARIANT[u.role]} label={u.role} />
                <button type="button" onClick={() => startEdit(u)} title={`Edit ${u.email}`} aria-label={`Edit ${u.email}`} className="p-1.5 rounded-full text-slate-500 hover:text-blue-600 min-w-[44px] min-h-[44px] md:min-w-0 md:min-h-0 flex items-center justify-center">
                  <Pencil className="w-3.5 h-3.5" />
                </button>
                {!isSelf && (
                  <button type="button" onClick={() => setPendingDelete(u)} title={`Delete ${u.email}`} aria-label={`Delete ${u.email}`} className="p-1.5 rounded-full text-slate-500 hover:text-rose-600 min-w-[44px] min-h-[44px] md:min-w-0 md:min-h-0 flex items-center justify-center">
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
              );
            })}
          </div>
          <form onSubmit={handleCreate} noValidate className="pt-3 border-t border-slate-900/10 dark:border-white/10">
            <fieldset disabled={loadFailed} className="space-y-2 min-w-0">
            <div className="flex gap-2">
              <div className="flex-1 min-w-0">
                <TextInput
                  label="Full name"
                  isLabelHidden
                  size="sm"
                  value={name}
                  onChange={setName}
                  placeholder="Full name"
                  isRequired
                />
              </div>
              <div className="w-32 md:w-28 shrink-0">
                <Selector
                  label="Role"
                  isLabelHidden
                  size="sm"
                  options={ROLES}
                  value={role}
                  onChange={(v: string | null) => { if (v !== null) setRole(v as Role); }}
                />
              </div>
            </div>
            <div className="flex gap-2">
              <div className="flex-1 min-w-0">
                <TextInput
                  label="Email"
                  isLabelHidden
                  type="email"
                  size="sm"
                  value={email}
                  onChange={setEmail}
                  placeholder="Email"
                  isRequired
                />
              </div>
              <div className="w-32 shrink-0">
                <TextInput
                  label="Password (8+)"
                  isLabelHidden
                  type="password"
                  size="sm"
                  value={password}
                  onChange={setPassword}
                  placeholder="Password (8+)"
                  isRequired
                />
              </div>
            </div>
            <Selector
              label="Link team member"
              isLabelHidden
              size="sm"
              options={linkOptions}
              value={memberId === '' ? null : memberId}
              onChange={(v) => setMemberId(v ?? '')}
              placeholder="Link team member (optional)"
              hasClear
            />
            <Button
              label="Create User"
              variant="primary"
              size="sm"
              type="submit"
              width="100%"
              isLoading={saving}
              isDisabled={loadFailed}
              className="pointer-coarse:min-h-[44px]"
            />
            </fieldset>
          </form>
    </Modal>
  );
}

export default UsersModal;
