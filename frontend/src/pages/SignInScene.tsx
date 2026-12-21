import { useEffect, useRef } from 'react';
import './sign-in.css';

/** One run across the screen: a smooth path of a few gentle waves, new each time. */
interface Run {
  dir: 1 | -1;
  from: number;
  end: number;
  speed: number;
  base: number;
  waves: { a: number; f: number; p: number }[];
  start: number;
}

const between = (low: number, high: number) => low + Math.random() * (high - low);

function newRun(width: number, height: number, start: number, last?: Run): Run {
  // Mostly left to right, sometimes back the other way, never the same path twice.
  const dir: 1 | -1 = last && Math.random() < 0.35 ? (last.dir === 1 ? -1 : 1) : 1;
  const room = height * 0.2;
  const waves = [0, 1].map(() => ({
    a: between(0.35, 1) * room * 0.6,
    f: (2 * Math.PI) / between(520, 1150),
    p: between(0, 2 * Math.PI),
  }));
  return {
    dir,
    from: dir === 1 ? -180 : width + 180,
    end: width + 600,
    speed: between(150, 190),
    base: height * between(0.3, 0.7),
    waves,
    start,
  };
}

function heightAt(run: Run, x: number, height: number) {
  const y = run.waves.reduce((sum, w) => sum + w.a * Math.sin(w.f * x + w.p), run.base);
  return Math.min(height * 0.86, Math.max(height * 0.14, y));
}

function slopeAt(run: Run, x: number, height: number) {
  return (heightAt(run, x + 2, height) - heightAt(run, x - 2, height)) / 4;
}

// Distance behind the card, along the path.
const DOTS = [88, 108, 124];
const GAP = 205;

/** The moving background of the design: a robot chasing a payment card. Decoration only. */
export function SignInScene() {
  const scene = useRef<HTMLDivElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const bot = useRef<HTMLDivElement>(null);
  const dots = useRef<(HTMLDivElement | null)[]>([]);

  useEffect(() => {
    const box = scene.current;
    if (!box || typeof requestAnimationFrame !== 'function') return;
    const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
    let { width, height } = box.getBoundingClientRect();
    let run = newRun(width, height, performance.now());
    let frame = 0;

    const place = (now: number) => {
      const travelled = still ? width * 0.62 + 180 : ((now - run.start) / 1000) * run.speed;
      const cardX = run.from + run.dir * travelled;
      // The robot nearly catches up, then falls back a little: it looks alive, never mechanical.
      const gap = GAP + (still ? 0 : 22 * Math.sin(now / 950));
      const put = (el: HTMLElement | null | undefined, behind: number, turn: (angle: number) => string) => {
        if (!el) return;
        const x = cardX - run.dir * behind;
        const y = heightAt(run, x, height);
        const angle = (Math.atan(slopeAt(run, x, height)) * 180) / Math.PI;
        el.style.transform = `translate(${x}px, ${y}px) translate(-50%, -50%) ${turn(angle)}`;
      };
      const wobble = still ? 0 : 4 * Math.sin(now / 260);
      put(card.current, 0, (a) => `rotate(${a * 0.8 + wobble}deg)`);
      DOTS.forEach((behind, i) => put(dots.current[i], behind, () => ''));
      if (bot.current) bot.current.dataset.dir = run.dir === 1 ? 'right' : 'left';
      put(bot.current, gap, (a) => `rotate(${a * 0.7 + 7 * run.dir}deg) scaleX(${run.dir})`);
      return travelled - gap;
    };

    if (still) {
      place(0);
      return;
    }
    const tick = (now: number) => {
      // Off the far side: wait a moment, then run again on a new path.
      if (place(now) > run.end) {
        ({ width, height } = box.getBoundingClientRect());
        run = newRun(width, height, now + between(600, 2200), run);
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, []);

  return (
    <div ref={scene} aria-hidden="true" className="pointer-events-none absolute inset-0">
      <div className="drift top-[10%] left-[58%] h-14 w-55 bg-sidebar-active" />
      <div className="drift drift-2 top-[78%] left-[80%] h-14 w-35 bg-brand-hover" />
      <div className="drift drift-3 top-[84%] left-[36%] size-14 bg-sidebar-active" />
      <div className="drift drift-4 top-[18%] left-[88%] size-6 bg-accent" />

      {[
        'size-2.5 opacity-70',
        'size-[7px] opacity-50',
        'size-[5px] opacity-35',
      ].map((look, i) => (
        <div
          key={look}
          ref={(el) => {
            dots.current[i] = el;
          }}
          className={`runner rounded-pill bg-on-sidebar-muted ${look}`}
        />
      ))}

      <div ref={card} className="runner">
        <div className="relative h-[86px] w-[136px] overflow-hidden rounded-[12px] bg-brand-soft shadow-[0_12px_30px_rgba(45,27,78,.35)]">
          <div className="absolute inset-x-0 top-[54px] h-2.5 bg-accent" />
          <div className="absolute top-[18px] left-3.5 h-5 w-[26px] rounded-[4px] bg-[#d29bd0]" />
          <svg
            className="absolute top-3.5 right-3 text-brand"
            width="20"
            height="20"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
          >
            <path d="M8 7a7 7 0 0 1 0 10M12 5a10 10 0 0 1 0 14M16 3a13 13 0 0 1 0 18" />
          </svg>
          <div className="absolute bottom-2 left-3.5 font-display text-[9px] leading-normal font-semibold tracking-[1.5px] text-brand">
            •••• 4821
          </div>
        </div>
      </div>

      <div ref={bot} className="runner">
        <div className="stride">
          {/* Facing right: one arm reaches for the card, the other swings behind, legs run. */}
          <svg width="116" height="126" viewBox="0 0 120 130" strokeLinecap="round" fill="none">
            <g className="limb leg-back">
              <path d="M52 96V117" stroke="#e3d3ec" strokeWidth="7" />
              <path d="M50 120h9" stroke="#b98fc7" strokeWidth="6" />
            </g>
            <g className="limb arm-back">
              <path d="M40 68L20 84" stroke="#e3d3ec" strokeWidth="7" />
              <circle cx="18" cy="86" r="5" fill="#b98fc7" />
            </g>
            <rect x="36" y="58" width="44" height="40" rx="14" fill="#f4e9f3" />
            {/* The C of the Credora logo. Turned back when the robot runs to the left, so it still reads. */}
            <g className="belly">
              <path
                transform="translate(58 78) scale(0.42) translate(-122.2 -121.3)"
                fill="#6e236a"
                d="M142.27,131.98c-3.71,6.43-10.65,10.76-18.61,10.76-11.86,0-21.47-9.61-21.47-21.47s9.61-21.48,21.47-21.48c7.86,0,14.73,4.22,18.47,10.52l-5.76,4.14c-2.42-4.53-7.21-7.61-12.71-7.61-7.96,0-14.42,6.46-14.42,14.42s6.46,14.42,14.42,14.42c5.6,0,10.45-3.18,12.84-7.85l5.77,4.14h0Z"
              />
            </g>
            <g className="limb leg-front">
              <path d="M66 96V117" stroke="#fff" strokeWidth="7" />
              <path d="M64 120h10" stroke="#d29bd0" strokeWidth="6" />
            </g>
            <g className="antenna">
              <path d="M48 15L42 4" stroke="#f4e9f3" strokeWidth="3" />
              <circle cx="41" cy="4" r="4" fill="#a47fd4" />
            </g>
            <rect x="24" y="14" width="70" height="46" rx="18" fill="#fff" />
            <circle cx="30" cy="37" r="4" fill="#d29bd0" />
            <rect x="40" y="24" width="48" height="25" rx="12.5" fill="#2d1b4e" />
            <g className="blink" fill="#d29bd0">
              <rect x="54" y="31" width="9" height="11" rx="4.5" />
              <rect x="71" y="31" width="9" height="11" rx="4.5" />
            </g>
            <g className="limb arm-front">
              <path d="M76 68L100 66" stroke="#fff" strokeWidth="7" />
              <path d="M100 66l8-8M100 66l10 3" stroke="#d29bd0" strokeWidth="5" />
            </g>
          </svg>
        </div>
      </div>
    </div>
  );
}
