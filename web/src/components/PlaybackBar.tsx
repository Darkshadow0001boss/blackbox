import React from "react";

interface PlaybackBarProps {
  totalSteps: number;
  cursorIndex: number;
  isPlaying: boolean;
  speed: number;
  onTogglePlay: () => void;
  onStepBack: () => void;
  onStepForward: () => void;
  onSeek: (index: number) => void;
  onSpeedChange: (speed: number) => void;
}

const SPEEDS = [0.5, 1, 2, 4];

export const PlaybackBar: React.FC<PlaybackBarProps> = ({
  totalSteps,
  cursorIndex,
  isPlaying,
  speed,
  onTogglePlay,
  onStepBack,
  onStepForward,
  onSeek,
  onSpeedChange,
}) => {
  const maxIdx = Math.max(0, totalSteps - 1);

  return (
    <div className="playback-bar" role="region" aria-label="Trace playback controls">
      <div className="playback-buttons">
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={onStepBack}
          disabled={totalSteps === 0 || cursorIndex <= 0}
          title="Previous step (←)"
        >
          ⏮ Step
        </button>
        <button
          type="button"
          className="btn btn-accent btn-sm"
          onClick={onTogglePlay}
          disabled={totalSteps === 0}
          title="Play / Pause (Space)"
        >
          {isPlaying ? "⏸ Pause" : "▶ Play"}
        </button>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={onStepForward}
          disabled={totalSteps === 0 || cursorIndex >= maxIdx}
          title="Next step (→)"
        >
          Step ⏭
        </button>
      </div>

      <div className="playback-scrubber">
        <span className="mono playback-counter">
          Step {totalSteps === 0 ? 0 : cursorIndex + 1} / {totalSteps}
        </span>
        <input
          type="range"
          min={0}
          max={maxIdx}
          value={Math.min(cursorIndex, maxIdx)}
          onChange={(e) => onSeek(Number(e.target.value))}
          disabled={totalSteps === 0}
          aria-label="Scrub steps"
        />
      </div>

      <div className="playback-speed">
        <label htmlFor="pb-speed">Speed</label>
        <select
          id="pb-speed"
          value={speed}
          onChange={(e) => onSpeedChange(Number(e.target.value))}
        >
          {SPEEDS.map((s) => (
            <option key={s} value={s}>
              {s}×
            </option>
          ))}
        </select>
        <span className="playback-hint" title="Space: play/pause, ←/→: step, j/k: next/prev flagged">
          Space · ←/→ · j/k
        </span>
      </div>
    </div>
  );
};
