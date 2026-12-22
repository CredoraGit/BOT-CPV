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
    from: dir === 1 ? -200 : width + 200,
    end: width + 650,
    speed: between(165, 205),
    base: height * between(0.28, 0.62),
    waves,
    start,
  };
}

// Kept clear of the logo at the top and the platform name at the bottom.
function heightAt(run: Run, x: number, height: number) {
  const y = run.waves.reduce((sum, w) => sum + w.a * Math.sin(w.f * x + w.p), run.base);
  return Math.min(height * 0.72, Math.max(height * 0.2, y));
}

function slopeAt(run: Run, x: number, height: number) {
  return (heightAt(run, x + 2, height) - heightAt(run, x - 2, height)) / 4;
}

// How far the robot runs behind the card, along the path.
const GAP = 265;

/** The moving background of the design: a robot chasing a payment card. Decoration only. */
export function SignInScene() {
  const scene = useRef<HTMLDivElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const bot = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const box = scene.current;
    if (!box || typeof requestAnimationFrame !== 'function') return;
    const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
    let { width, height } = box.getBoundingClientRect();
    const resized = new (window.ResizeObserver ?? class { observe() {} disconnect() {} })(() => {
      ({ width, height } = box.getBoundingClientRect());
    });
    resized.observe(box);
    let run = newRun(width, height, performance.now());
    let frame = 0;

    const place = (now: number) => {
      const travelled = still ? width * 0.62 + 200 : ((now - run.start) / 1000) * run.speed;
      const cardX = run.from + run.dir * travelled;
      // Bursts of speed: the robot lunges and nearly grabs the card, which jumps away.
      const surge = still ? 0 : Math.max(0, Math.sin(now / 1300)) ** 3;
      const gap = GAP - 55 * surge + (still ? 0 : 10 * Math.sin(now / 410));
      const dodge = 28 * surge * Math.sin(now / 160);
      const put = (el: HTMLElement | null, behind: number, lift: number, turn: (angle: number) => string) => {
        if (!el) return;
        const x = cardX - run.dir * behind;
        const y = heightAt(run, x, height) - lift;
        const angle = (Math.atan(slopeAt(run, x, height)) * 180) / Math.PI;
        el.style.transform = `translate(${x}px, ${y}px) translate(-50%, -50%) ${turn(angle)}`;
      };
      const flutter = still ? 0 : 5 * Math.sin(now / 230) + 10 * surge * Math.sin(now / 90);
      const side = run.dir === 1 ? 'right' : 'left';
      for (const el of [card.current, bot.current]) if (el) el.dataset.dir = side;
      put(card.current, 0, Math.abs(dodge), (a) => `rotate(${a * 0.8 + flutter}deg)`);
      // Leaning into the run, more when it lunges.
      put(bot.current, gap, 0, (a) => `rotate(${a * 0.7 + (12 + 8 * surge) * run.dir}deg) scaleX(${run.dir})`);
      return travelled - gap;
    };

    if (still) {
      place(0);
      return () => resized.disconnect();
    }
    const tick = (now: number) => {
      // Off the far side: wait a moment, then run again on a new path.
      if (place(now) > run.end) run = newRun(width, height, now + between(600, 2200), run);
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(frame);
      resized.disconnect();
    };
  }, []);

  return (
    <div ref={scene} aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden">
      <div className="drift top-[10%] left-[58%] h-14 w-55 bg-sidebar-active" />
      <div className="drift drift-2 top-[78%] left-[80%] h-14 w-35 bg-brand-hover" />
      <div className="drift drift-3 top-[84%] left-[36%] size-14 bg-sidebar-active" />
      <div className="drift drift-4 top-[18%] left-[88%] size-6 bg-accent" />

      <div ref={card} className="runner">
        {/* Wind behind the card. */}
        <svg className="card-wind" width="90" height="86" viewBox="0 0 90 86" fill="none" strokeLinecap="round">
          <path className="whoosh" d="M88 14H34" stroke="#e6cfe3" strokeWidth="3" />
          <path className="whoosh w2" d="M84 40H10" stroke="#e6cfe3" strokeWidth="3" />
          <path className="whoosh w3" d="M88 66H44" stroke="#e6cfe3" strokeWidth="3" />
        </svg>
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
        {/*
          Facing right. Each arm and leg has two parts that bend at the elbow or knee, so it can
          run like a person: legs reach, push and kick back, the far arm pumps, the near arm grabs.
        */}
        <svg width="196" height="202" viewBox="0 0 170 175" strokeLinecap="round" fill="none">
          <ellipse className="bot-shadow" cx="88" cy="167" rx="34" ry="5" fill="#2d1b4e" />
          <g stroke="#e6cfe3" strokeWidth="2.5">
            <path className="speed" d="M6 58H46" />
            <path className="speed s2" d="M16 76H52" />
            <path className="speed s3" d="M2 94H38" />
          </g>
          <g fill="#e3d3ec">
            <circle className="dust" cx="54" cy="160" r="7" />
            <circle className="dust d2" cx="38" cy="157" r="5" />
            <circle className="dust d3" cx="66" cy="164" r="3.5" />
          </g>

          <g className="stride">
            <g className="thigh leg-b">
              <path d="M80 116V136" stroke="#e3d3ec" strokeWidth="9" />
              <g className="shin leg-b">
                <path d="M80 136V154" stroke="#e3d3ec" strokeWidth="9" />
                <path d="M78 158h13" stroke="#8f6cc4" strokeWidth="9" />
              </g>
              <circle cx="80" cy="136" r="4.5" fill="#c9a6d6" />
            </g>

            <g className="upper arm-b">
              <path d="M70 84V101" stroke="#e3d3ec" strokeWidth="8" />
              <g className="fore arm-b">
                <path d="M70 101V115" stroke="#e3d3ec" strokeWidth="8" />
                <circle cx="70" cy="119" r="5.5" fill="#8f6cc4" />
              </g>
              <circle cx="70" cy="101" r="4.5" fill="#c9a6d6" />
            </g>

            <rect x="64" y="74" width="48" height="46" rx="17" fill="#f4e9f3" />
            <g className="belly">
              <path
                transform="translate(88 97) scale(0.42) translate(-122.2 -121.3)"
                fill="#6e236a"
                d="M142.27,131.98c-3.71,6.43-10.65,10.76-18.61,10.76-11.86,0-21.47-9.61-21.47-21.47s9.61-21.48,21.47-21.48c7.86,0,14.73,4.22,18.47,10.52l-5.76,4.14c-2.42-4.53-7.21-7.61-12.71-7.61-7.96,0-14.42,6.46-14.42,14.42s6.46,14.42,14.42,14.42c5.6,0,10.45-3.18,12.84-7.85l5.77,4.14h0Z"
              />
            </g>

            <g className="thigh leg-a">
              <path d="M94 116V136" stroke="#c9a6d6" strokeWidth="12" />
              <path d="M94 116V136" stroke="#fff" strokeWidth="9" />
              <g className="shin leg-a">
                <path d="M94 136V154" stroke="#c9a6d6" strokeWidth="12" />
                <path d="M94 136V154" stroke="#fff" strokeWidth="9" />
                <path d="M92 158h14" stroke="#a47fd4" strokeWidth="9" />
              </g>
              <circle cx="94" cy="136" r="4.5" fill="#d29bd0" />
            </g>

            <g className="head">
              <g className="antenna">
                <path d="M76 17L68 6" stroke="#f4e9f3" strokeWidth="3" />
                <circle cx="67" cy="5" r="5" fill="#a47fd4" />
              </g>
              <rect x="56" y="16" width="72" height="56" rx="22" fill="#fff" />
              <circle cx="63" cy="44" r="5.5" fill="#d29bd0" />
              <rect x="72" y="28" width="50" height="31" rx="15.5" fill="#2d1b4e" />
              {/* Determined eyes: the tops slant down towards the middle. */}
              <g className="blink" fill="#d29bd0">
                <path d="M80 38L92 42.5V48Q92 51 89 51H83Q80 51 80 48Z" />
                <path d="M113 38L101 42.5V48Q101 51 104 51H110Q113 51 113 48Z" />
              </g>
            </g>

            <g className="upper arm-a">
              <path d="M106 84V101" stroke="#c9a6d6" strokeWidth="11" />
              <path d="M106 84V101" stroke="#fff" strokeWidth="8" />
              <g className="fore arm-a">
                <path d="M106 101V114" stroke="#c9a6d6" strokeWidth="11" />
                <path d="M106 101V114" stroke="#fff" strokeWidth="8" />
                <g className="grab" stroke="#a47fd4" strokeWidth="4">
                  <path d="M106 118l-5 7M106 118v8M106 118l5 7" />
                </g>
                <circle cx="106" cy="118" r="6" fill="#a47fd4" />
              </g>
              <circle cx="106" cy="101" r="4.5" fill="#d29bd0" />
            </g>
          </g>
        </svg>
      </div>
    </div>
  );
}
