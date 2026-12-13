import { useId } from "react";

export function Landscape({
  kind = "moon",
  className = "",
}: {
  kind?: string;
  className?: string;
}) {
  const identity = useId().replace(/:/g, "");
  const palette =
    kind === "sea"
      ? ["#122d36", "#7caaa8", "#b1ccc0", "#153d46", "#214a50"]
      : kind === "mountain"
        ? ["#c1bba1", "#e3debd", "#f7ebc4", "#565f45", "#6c795c"]
        : kind === "rose"
          ? ["#422d3e", "#b58291", "#f1d4cc", "#5c3b51", "#78516a"]
          : ["#292941", "#81809e", "#e6dfcb", "#38374f", "#535069"];
  return (
    <svg
      className={className}
      viewBox="0 0 400 500"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      preserveAspectRatio="xMidYMid slice"
    >
      <defs>
        <linearGradient
          id={`${identity}-sky`}
          x1="200"
          y1="0"
          x2="200"
          y2="500"
          gradientUnits="userSpaceOnUse"
        >
          <stop stopColor={palette[0]} />
          <stop offset="1" stopColor={palette[1]} />
        </linearGradient>
        <radialGradient id={`${identity}-moon`}>
          <stop stopColor={palette[2]} />
          <stop offset=".7" stopColor={palette[2]} />
          <stop offset="1" stopColor={palette[1]} />
        </radialGradient>
        <pattern
          id={`${identity}-grain`}
          width="7"
          height="9"
          patternUnits="userSpaceOnUse"
        >
          <circle cx="1" cy="1" r=".5" fill="#fff" opacity=".15" />
          <circle cx="5" cy="6" r=".55" fill="#000" opacity=".17" />
        </pattern>
      </defs>
      <path fill={`url(#${identity}-sky)`} d="M0 0h400v500H0z" />
      <circle
        cx={kind === "sea" ? 280 : 245}
        cy={kind === "mountain" ? 136 : 173}
        r={kind === "mountain" ? 55 : 78}
        fill={`url(#${identity}-moon)`}
        opacity=".9"
      />
      {kind === "moon" && (
        <>
          <ellipse
            cx="245"
            cy="173"
            rx="135"
            ry="43"
            stroke="#ece4d1"
            strokeWidth=".7"
            opacity=".4"
            transform="rotate(-32 245 173)"
          />
          <circle cx="284" cy="150" r="27" fill="#aaa394" opacity=".18" />
          <circle cx="216" cy="187" r="15" fill="#8c8b85" opacity=".18" />
          <circle cx="235" cy="139" r="10" fill="#aaa394" opacity=".2" />
        </>
      )}
      {[0, 1, 2, 3, 4, 5, 6, 7, 8].map((index) => (
        <circle
          key={index}
          cx={(index * 67 + 27) % 385}
          cy={(index * 37 + 31) % 270}
          r={index % 3 === 0 ? 1.1 : 0.7}
          fill="#f0e9d5"
          opacity=".7"
        />
      ))}
      {kind === "sea" ? (
        <>
          <path d="M0 280Q100 270 200 285T400 280V500H0Z" fill="#315d60" />
          <path
            d="M0 310Q100 295 210 320T400 310"
            stroke="#9cb8a9"
            opacity=".4"
          />
          <path
            d="M0 355Q90 330 210 355T400 345"
            stroke="#9cb8a9"
            opacity=".3"
          />
          <path
            d="M0 408Q120 370 230 397T400 385"
            stroke="#9cb8a9"
            opacity=".3"
          />
          <path
            d="M0 455Q100 420 200 445T400 435"
            stroke="#9cb8a9"
            opacity=".2"
          />
          <path d="M205 312h83l-16 16h-54Z" fill="#102b34" />
          <path d="M248 242v72" stroke="#d9d5bc" strokeWidth="1.4" />
          <path d="m245 246-34 58h34Z" fill="#d9d5bc" opacity=".9" />
          <path d="m252 259 28 45h-28Z" fill="#c4c3ad" opacity=".7" />
        </>
      ) : (
        <>
          <path
            d="m0 354 55-60 54 32 88-104 64 77 66-43 73 73V500H0Z"
            fill={palette[4]}
          />
          <path
            d="m0 409 87-92 64 60 78-75 84 79 87-36v155H0Z"
            fill={palette[3]}
          />
          <path
            d="m0 460 66-65 63 32 91-49 82 64 98-56v114H0Z"
            fill={palette[0]}
            opacity=".85"
          />
          <path
            d="m188 235 9-13 30 36-25-12-12 8-13-6Z"
            fill={palette[2]}
            opacity=".3"
          />
        </>
      )}
      <path fill={`url(#${identity}-grain)`} d="M0 0h400v500H0z" />
    </svg>
  );
}

export function Cover({
  title,
  subtitle,
  kind,
  compact = false,
}: {
  title: string;
  subtitle?: string;
  kind: string;
  compact?: boolean;
}) {
  return (
    <div className={`book-art book-art-${kind} ${compact ? "compact" : ""}`}>
      <Landscape kind={kind} />
      <div className="book-spine" />
      <div className="book-typeset">
        <span className="cover-kicker">A NOVELOS ORIGINAL</span>
        <h3>{title}</h3>
        <span className="cover-subtitle">
          {subtitle || "A STORY WAITING TO BE TOLD"}
        </span>
        <span className="cover-edition">故事未完 · 敬请想象</span>
      </div>
    </div>
  );
}

export function OrbitArtwork() {
  return (
    <div className="orbit-art" aria-hidden="true">
      <svg viewBox="0 0 500 280" fill="none">
        <defs>
          <radialGradient id="hero-moon">
            <stop stopColor="#e7e1d4" />
            <stop offset=".65" stopColor="#cec7c2" />
            <stop offset="1" stopColor="#9890a2" />
          </radialGradient>
          <linearGradient id="hero-land">
            <stop stopColor="#747087" />
            <stop offset="1" stopColor="#333340" />
          </linearGradient>
        </defs>
        <ellipse
          cx="290"
          cy="137"
          rx="177"
          ry="64"
          stroke="#bcb1d5"
          opacity=".3"
          transform="rotate(-24 290 137)"
        />
        <ellipse
          cx="290"
          cy="137"
          rx="112"
          ry="106"
          stroke="#bcb1d5"
          opacity=".15"
        />
        <circle cx="290" cy="137" r="82" fill="url(#hero-moon)" />
        <circle cx="271" cy="108" r="23" fill="#8c8192" opacity=".1" />
        <circle cx="313" cy="157" r="35" fill="#8c8192" opacity=".1" />
        <circle cx="268" cy="166" r="13" fill="#8c8192" opacity=".15" />
        <path
          d="m60 280 83-82 71 43 55-66 79 62 69-29 83 72"
          fill="url(#hero-land)"
        />
        <path d="m192 280 91-76 95 52 68-25 54 49" fill="#34343e" />
        <circle cx="136" cy="174" r="4" fill="#c2b5e5" />
        <circle cx="415" cy="69" r="2" fill="#c2b5e5" />
        <path
          d="M185 55v10m-5-5h10M409 148v8m-4-4h8"
          stroke="#c2b5e5"
          opacity=".7"
        />
        <path
          d="m238 246 3-17 5 17m-6-12h5"
          stroke="#d9cbdc"
          strokeWidth="1.4"
        />
      </svg>
      <span className="orbit-caption">
        EVERY GREAT STORY BEGINS WITH A LITTLE WONDER.
      </span>
    </div>
  );
}
