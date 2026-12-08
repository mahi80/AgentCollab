"use client";

import { useId } from "react";

/** The coach: a person, drawn. Two to choose from (Maya, Arjun). Their expression says the project's state for whoever
 *  does not see colour (the ring around them says it too): a warm smile when things run, a wave and a big smile when
 *  something waits for you, raised brows and an "oh" when something is stuck, closed eyes when nothing is going on. */
const LOOK = {
  maya: { skin: ["#f3c7a5", "#d99a74"], hair: "#2a1712", shirt: ["#7b61ff", "#5a43d6"], lip: "#c0504a" },
  arjun: { skin: ["#e2ad86", "#bf825c"], hair: "#1d1410", shirt: ["#1f9d8b", "#147567"], lip: "#a8574c" },
} as const;
const RING: Record<string, [string, string]> = {
  happy: ["#dff7ec", "#bfeed8"], waving: ["#fff1c9", "#ffe08a"], worried: ["#ffe1dc", "#ffc2b8"],
  resting: ["#eef1f4", "#dde3e8"], cheering: ["#e6f0ff", "#c9dcff"],
};
export type Coach = keyof typeof LOOK;

export default function Face({ mood, who = "maya" }: { mood: string; who?: string }) {
  const id = useId().replace(/:/g, "");
  const c = LOOK[(who in LOOK ? who : "maya") as Coach];
  const maya = who !== "arjun";
  const ring = RING[mood] || RING.happy;
  const closed = mood === "resting";
  const brow = (d: string) => <path d={d} stroke={c.hair} strokeWidth={mood === "worried" ? 1.3 : maya ? 1.15 : 1.5} fill="none" strokeLinecap="round" />;
  const eye = (x: number) => (
    <g key={x} className="eye">
      <path d={`M${x - 3} 26.2 C${x - 1.6} 24.2 ${x + 1.6} 24.2 ${x + 3} 26.2 C${x + 1.6} 27.9 ${x - 1.6} 27.9 ${x - 3} 26.2 Z`} fill="#fff" />
      <circle cx={x} cy="26.1" r="1.75" fill="#5a3825" /><circle cx={x} cy="26.1" r=".85" fill="#120a07" />
      <circle cx={x + 0.6} cy="25.5" r=".5" fill="#fff" />
      <path d={`M${x - 3.2} 26.2 C${x - 1.6} 23.9 ${x + 1.6} 23.9 ${x + 3.2} 26.2`} stroke="#2b1a14" strokeWidth={maya ? 0.95 : 0.7} fill="none" strokeLinecap="round" />
    </g>
  );
  return (
    <svg className="face" viewBox="0 0 64 64" aria-hidden="true">
      <defs>
        <radialGradient id={`bg${id}`} cx="50%" cy="35%" r="70%"><stop offset="0" stopColor={ring[0]} /><stop offset="1" stopColor={ring[1]} /></radialGradient>
        <radialGradient id={`sk${id}`} cx="45%" cy="40%" r="65%"><stop offset="0" stopColor={c.skin[0]} /><stop offset=".75" stopColor={c.skin[0]} /><stop offset="1" stopColor={c.skin[1]} /></radialGradient>
        <linearGradient id={`sh${id}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={c.shirt[0]} /><stop offset="1" stopColor={c.shirt[1]} /></linearGradient>
        <radialGradient id={`bl${id}`}><stop offset="0" stopColor="#ef7f73" stopOpacity=".45" /><stop offset="1" stopColor="#ef7f73" stopOpacity="0" /></radialGradient>
        <clipPath id={`cl${id}`}><circle cx="32" cy="32" r="31" /></clipPath>
      </defs>
      <circle cx="32" cy="32" r="31" fill={`url(#bg${id})`} />
      <g clipPath={`url(#cl${id})`}>
        {maya && <path d="M15 30 C13 14 22 9 32 9 C42 9 51 14 49 30 C50 40 52 50 50 58 L14 58 C12 50 14 40 15 30 Z" fill={c.hair} />}
        <path d="M6 64 C7 52 17 47 32 47 C47 47 57 52 58 64 Z" fill={`url(#sh${id})`} />
        <path d="M27 40 L37 40 L37.5 48 C35 50.5 29 50.5 26.5 48 Z" fill={c.skin[1]} />
        {maya ? <path d="M25 47.5 C28 51 36 51 39 47.5 L41 49 C37 53.5 27 53.5 23 49 Z" fill="#fff" opacity=".85" />
          : <path d="M25.5 47 L32 53 L38.5 47 L41 49 L32 56 L23 49 Z" fill="#fff" opacity=".9" />}
        <ellipse cx="18.6" cy="30" rx="2.4" ry="3.6" fill={c.skin[1]} /><ellipse cx="45.4" cy="30" rx="2.4" ry="3.6" fill={c.skin[1]} />
        <path d="M19.5 27 C19.5 17 25 13.5 32 13.5 C39 13.5 44.5 17 44.5 27 C44.5 35.5 39.5 42.5 32 42.5 C24.5 42.5 19.5 35.5 19.5 27 Z" fill={`url(#sk${id})`} />
        {!maya && <path d="M20.5 30 C21.5 37.5 26 42.5 32 42.5 C38 42.5 42.5 37.5 43.5 30 C41 35 37.5 37.6 32 37.6 C26.5 37.6 23 35 20.5 30 Z" fill={c.hair} opacity=".13" />}
        {maya ? (<>
          <path d="M19 27 C17.5 15 24 10.5 32.5 10.5 C41 10.5 47 15.5 45.2 27.5 C44 21 41 17.5 35.5 16.2 C31 19.5 25 21.5 19 27 Z" fill={c.hair} />
          <path d="M44 22 C46 26 46.5 33 45.5 40 L47.5 38 C48.5 31 47.5 25 44 22 Z" fill={c.hair} />
        </>) : <path d="M19.2 25.5 C18 15 24.5 10.8 32.5 10.8 C40.5 10.8 46.4 15 44.8 25.5 C43.6 20.4 41.6 18.3 38.5 17.4 C34 18.8 27 18.4 22.8 17.8 C21 19.8 19.8 22 19.2 25.5 Z" fill={c.hair} />}
        {mood === "worried" ? (<>{brow("M23.6 21.2 C25.4 19.6 27.6 19.4 29.2 20.4")}{brow("M40.4 21.2 C38.6 19.6 36.4 19.4 34.8 20.4")}</>)
          : (<>{brow("M23.4 22.4 C25.2 21 27.6 20.8 29.4 21.6")}{brow("M40.6 22.4 C38.8 21 36.4 20.8 34.6 21.6")}</>)}
        {closed ? (<>
          <path d="M23.8 26.4 C25.4 28 27.6 28 29.2 26.4" stroke="#2b1a14" strokeWidth="1.1" fill="none" strokeLinecap="round" />
          <path d="M34.8 26.4 C36.4 28 38.6 28 40.2 26.4" stroke="#2b1a14" strokeWidth="1.1" fill="none" strokeLinecap="round" />
        </>) : (<>{[26.5, 37.5].map(eye)}
          {maya && <path d="M23.1 25.6 l-.9 -.6 M40.9 25.6 l.9 -.6" stroke="#2b1a14" strokeWidth=".7" strokeLinecap="round" />}</>)}
        <path d="M32.6 27.5 C33 30.5 33.8 32 33.2 32.8 C32.6 33.4 31.4 33.3 30.8 32.9" stroke={c.skin[1]} strokeWidth="1" fill="none" strokeLinecap="round" />
        <ellipse cx="23.8" cy="32" rx="3.6" ry="2.4" fill={`url(#bl${id})`} /><ellipse cx="40.2" cy="32" rx="3.6" ry="2.4" fill={`url(#bl${id})`} />
        {mood === "worried" ? <ellipse cx="32" cy="37" rx="1.8" ry="2.1" fill="#6e2620" />
          : mood === "waving" || mood === "cheering" ? (<>
            <path d="M26.6 35.2 C29 39.8 35 39.8 37.4 35.2 C34.6 36 29.4 36 26.6 35.2 Z" fill="#6e2620" />
            <path d="M27.6 35.5 C30 36.3 34 36.3 36.4 35.5 L36 36.4 C33.6 37 30.4 37 28 36.4 Z" fill="#fff" /></>)
            : closed ? <path d="M28.6 36 C30.6 37.4 33.4 37.4 35.4 36" stroke={c.lip} strokeWidth="1.2" fill="none" strokeLinecap="round" />
              : <path d="M27.4 35.4 C29.6 38.6 34.4 38.6 36.6 35.4 C34.2 36.4 29.8 36.4 27.4 35.4 Z" fill={c.lip} />}
        {mood === "waving" && <g className="hand"><path d="M52 50 C51 46 51.5 42 53 39 C53.8 37.6 55.4 38 55.3 39.6 L55 43 L56.2 37.4 C56.6 35.8 58.4 36 58.3 37.7 L57.6 43 L58.8 38.6 C59.3 37.1 61 37.5 60.8 39.1 L59.8 45 C60.6 43.6 62.3 44 62 45.6 C61.4 49 59.5 52 56 53 Z" fill={`url(#sk${id})`} /></g>}
      </g>
    </svg>
  );
}
