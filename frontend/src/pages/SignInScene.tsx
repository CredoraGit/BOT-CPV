import './sign-in.css';

/** The moving background of the design: a robot chasing a payment card. Decoration only. */
export function SignInScene() {
  return (
    <div aria-hidden="true" className="pointer-events-none absolute inset-0">
      <div className="drift top-[10%] left-[58%] h-14 w-55 bg-sidebar-active" />
      <div className="drift drift-2 top-[78%] left-[80%] h-14 w-35 bg-brand-hover" />
      <div className="drift drift-3 top-[84%] left-[36%] size-14 bg-sidebar-active" />
      <div className="drift drift-4 top-[18%] left-[88%] size-6 bg-accent" />

      <div className="lane delay-dot-1">
        <div className="bob">
          <div className="mt-[38px] -ml-[26px] size-2.5 rounded-pill bg-on-sidebar-muted opacity-70" />
        </div>
      </div>
      <div className="lane delay-dot-2">
        <div className="bob">
          <div className="mt-10 -ml-[26px] size-[7px] rounded-pill bg-on-sidebar-muted opacity-50" />
        </div>
      </div>
      <div className="lane delay-dot-3">
        <div className="bob">
          <div className="mt-[41px] -ml-[26px] size-[5px] rounded-pill bg-on-sidebar-muted opacity-35" />
        </div>
      </div>

      <div className="lane delay-card">
        <div className="bob">
          <div className="tilt relative h-[86px] w-[136px] overflow-hidden rounded-[12px] bg-brand-soft shadow-[0_12px_30px_rgba(45,27,78,.35)]">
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
      </div>

      <div className="lane">
        <div className="bob">
          <div className="lunge -mt-3.5 ml-6">
            <svg width="132" height="104" viewBox="0 0 132 104" strokeLinecap="round" fill="none">
              <path d="M44 16L40 5" stroke="#f4e9f3" strokeWidth="3" />
              <circle cx="39" cy="4" r="4" fill="#a47fd4" />
              <g className="arm">
                <path d="M70 34L104 20" stroke="#fff" strokeWidth="7" />
                <path d="M104 20l10-8M104 20l12 2" stroke="#d29bd0" strokeWidth="5" />
              </g>
              <g className="arm arm-lower">
                <path d="M70 62L104 78" stroke="#fff" strokeWidth="7" />
                <path d="M104 78l12-2M104 78l10 8" stroke="#d29bd0" strokeWidth="5" />
              </g>
              <rect x="12" y="16" width="64" height="50" rx="18" fill="#fff" />
              <rect x="20" y="26" width="48" height="26" rx="13" fill="#2d1b4e" />
              <path d="M28 30L42 35M60 30L48 35" stroke="#d29bd0" strokeWidth="3" />
              <g className="blink" fill="#d29bd0">
                <rect x="30" y="37" width="10" height="8" rx="4" />
                <rect x="50" y="37" width="10" height="8" rx="4" />
              </g>
              <rect x="24" y="68" width="40" height="22" rx="11" fill="#f4e9f3" />
              <circle cx="44" cy="79" r="4" fill="#6e236a" />
            </svg>
          </div>
        </div>
      </div>
    </div>
  );
}
