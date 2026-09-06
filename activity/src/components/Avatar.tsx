import { useState } from "react";
import "./avatar.css";

/** Discord avatar with a graceful initials fallback. `url` comes from the bot
 *  (cdn.discordapp.com, first-party so it loads inside the Activity iframe);
 *  when it's missing or fails to load we draw colored initials instead. */
export function Avatar({
  url,
  name,
  size = 28,
}: {
  url?: string | null;
  name: string;
  size?: number;
}) {
  const [broken, setBroken] = useState(false);
  const showImg = url && !broken;
  const initials = name.trim().split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase() || "?";
  // Deterministic hue from the name so each player keeps a stable color.
  let hash = 0;
  for (let i = 0; i < name.length; i++) hash = (hash * 31 + name.charCodeAt(i)) | 0;
  const hue = Math.abs(hash) % 360;
  return showImg ? (
    <img
      className="avatar"
      src={url!}
      alt={name}
      width={size}
      height={size}
      style={{ width: size, height: size }}
      loading="lazy"
      onError={() => setBroken(true)}
    />
  ) : (
    <span
      className="avatar avatar--fallback"
      aria-label={name}
      style={{ width: size, height: size, fontSize: size * 0.4, background: `hsl(${hue} 45% 32%)` }}
    >
      {initials}
    </span>
  );
}
