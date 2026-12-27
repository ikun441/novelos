"use client";

import { ChangeEvent, FormEvent, useRef, useState } from "react";
import Image from "next/image";
import { Camera, Loader2, Check, Trash2 } from "lucide-react";
import { api, AuthorProfile } from "@/lib/api";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import { AppDialog, AppDialogClose } from "@/components/workspace-tools";

export function AuthorAvatar({ profile, className = "" }: { profile: AuthorProfile; className?: string }) {
  return <span className={`avatar author-avatar ${className}`} aria-hidden="true">
    {profile.avatar_url ? <Image src={profile.avatar_url} alt="" width={256} height={256} unoptimized /> : Array.from(profile.nickname)[0] || "作"}
  </span>;
}

export function AuthorProfileDialog({ profile, onClose, onSaved, notify }: {
  profile: AuthorProfile;
  onClose: () => void;
  onSaved: () => Promise<void>;
  notify: (message: string, error?: boolean) => void;
}) {
  const [nickname, setNickname] = useState(profile.nickname);
  const [avatar, setAvatar] = useState(profile.avatar_url);
  const [saving, setSaving] = useState(false);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);

  async function selectAvatar(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setError("");
    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
      setError("请选择 PNG、JPEG 或 WebP 图片。"); return;
    }
    if (file.size > 2 * 1024 * 1024) { setError("头像大小不能超过 2 MB。"); return; }
    setReading(true);
    try {
      const data = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result));
        reader.onerror = () => reject(new Error("图片读取失败，请重新选择。"));
        reader.readAsDataURL(file);
      });
      setAvatar(data);
    } catch (error) { setError((error as Error).message); }
    finally { setReading(false); }
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setError("");
    if (!nickname.trim()) { setError("请填写作者昵称。"); return; }
    setSaving(true);
    try {
      await api<AuthorProfile>("/profile", { method: "PUT", body: JSON.stringify({ nickname: nickname.trim(), avatar_data_url: avatar, revision: profile.revision }) });
      await onSaved();
      notify("作者资料已保存。");
      onClose();
    } catch (error) { setError((error as Error).message); }
    finally { setSaving(false); }
  }

  return <AppDialog title="作者资料" description="用你的名字，开启每一天的创作。" onClose={onClose}
    footer={<><AppDialogClose className="quiet-button">取消</AppDialogClose>
      <GlassButton material="tinted" className="glass-primary" type="submit" form="author-profile-form" disabled={saving || reading}>
        {saving ? <Loader2 size={15} className="spin" /> : <Check size={15} />}保存资料
      </GlassButton></>}>
    <form id="author-profile-form" className="tools-form author-profile-form" onSubmit={save}>
      <div className="author-photo-editor">
        <AuthorAvatar profile={{ ...profile, nickname, avatar_url: avatar }} className="author-avatar-large" />
        <div className="author-photo-options">
          <GlassButton onClick={() => input.current?.click()} disabled={reading || saving}>
            <Camera size={15} />{reading ? "读取中…" : "更换头像"}
          </GlassButton>
          {avatar && <button className="quiet-button" type="button" onClick={() => setAvatar(null)} disabled={saving}><Trash2 size={13} />使用昵称首字</button>}
          <p>PNG、JPEG、WebP · 最大 2 MB<br />自动居中裁剪为方形，仅保存在本机。</p>
        </div>
        <input ref={input} type="file" accept="image/png,image/jpeg,image/webp" aria-label="选择头像图片" className="sr-only" onChange={selectAvatar} tabIndex={-1} />
      </div>
      <label>作者昵称<input required maxLength={30} autoComplete="nickname" value={nickname} onChange={event => setNickname(event.target.value)} placeholder="你希望怎样被称呼" /></label>
      <div className="author-preview"><span>工作台问候预览</span><p>你好，{nickname.trim() || "作者"}。今天也写一点。</p></div>
      {error && <p className="form-error" role="alert">{error}</p>}
    </form>
  </AppDialog>;
}
