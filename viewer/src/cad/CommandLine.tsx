import { useImperativeHandle, useMemo, useRef, useState, type KeyboardEvent, type Ref } from 'react';
import { execute, suggest, type CommandContext } from './commands';
import { Icon } from './icons';

export interface LogLine { id: number; text: string; kind: 'cmd' | 'out' | 'err' }

export interface CommandLineHandle {
  /** focus the input, optionally starting it with `text` */
  focus(text?: string): void;
  /** append typed characters and focus (keys pressed over the drawing go here) */
  type(text: string): void;
}

interface Props {
  ctx: CommandContext;
  log: LogLine[];
  print: (lines: string[], kind: LogLine['kind']) => void;
  onClose: () => void;
  ref?: Ref<CommandLineHandle>;
}

const HISTORY_KEY = 'plan2struct-cmd-history';

function loadHistory(): string[] {
  try {
    const v = JSON.parse(window.localStorage.getItem(HISTORY_KEY) ?? '[]');
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string').slice(-50) : [];
  } catch {
    return [];
  }
}

/** The command line under the drawing: type a command, Enter runs it. */
export function CommandLine({ ctx, log, print, onClose, ref }: Props) {
  const [text, setText] = useState('');
  const [expanded, setExpanded] = useState(false);
  const [sugIdx, setSugIdx] = useState(0);
  const [focused, setFocused] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const history = useRef<string[]>(loadHistory());
  const hIdx = useRef<number>(-1);

  useImperativeHandle(ref, () => ({
    focus(t?: string) {
      if (t !== undefined) setText(t);
      inputRef.current?.focus();
    },
    type(t: string) {
      setText((x) => x + t);
      inputRef.current?.focus();
    },
  }), []);

  const sugs = useMemo(() => (focused ? suggest(text, ctx) : []), [text, ctx, focused]);
  const sel = Math.min(sugIdx, Math.max(0, sugs.length - 1));

  const run = (line: string) => {
    const t = line.trim();
    if (!t) {
      // Enter on an empty line: ends the running tool's step, or repeats the last command
      if (ctx.workspace === 'results') return;
      const tool = ctx.workspace === 'frame' ? ctx.frame : ctx.draft;
      if (tool.running) {
        const r = tool.enter();
        if (r?.out.length) print(r.out, r.ok ? 'out' : 'err');
      } else if (history.current.length) {
        run(history.current[history.current.length - 1]);
      }
      return;
    }
    print([t], 'cmd');
    const r = execute(t, ctx);
    if (r.out.length) print(r.out, r.ok ? 'out' : 'err');
    const h = history.current.filter((x) => x !== t);
    h.push(t);
    history.current = h.slice(-50);
    try { window.localStorage.setItem(HISTORY_KEY, JSON.stringify(history.current)); } catch { /* storage blocked */ }
    hIdx.current = -1;
    setText('');
    setSugIdx(0);
    if (r.out.length > 3) setExpanded(true);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      run(text);
    } else if (e.key === 'Tab') {
      if (sugs.length) {
        e.preventDefault();
        setText(sugs[sel].value);
        setSugIdx(0);
      }
    } else if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      if (text) setText('');
      else if ((ctx.workspace === 'draft' && ctx.draft.cancel()) || (ctx.workspace === 'frame' && ctx.frame.cancel())) print(['*Cancel*'], 'out');
      else inputRef.current?.blur();
      hIdx.current = -1;
    } else if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
      e.preventDefault();
      const up = e.key === 'ArrowUp';
      if (sugs.length > 1 && text.trim()) {
        setSugIdx((i) => (i + (up ? -1 : 1) + sugs.length) % sugs.length);
        return;
      }
      const h = history.current;
      if (!h.length) return;
      let i = hIdx.current < 0 ? h.length : hIdx.current;
      i = up ? Math.max(0, i - 1) : i + 1;
      if (i >= h.length) { hIdx.current = -1; setText(''); return; }
      hIdx.current = i;
      setText(h[i]);
    }
  };

  const shown = expanded ? log.slice(-14) : log.slice(-3);

  return (
    <div className={`cmdline ${expanded ? 'expanded' : ''}`}>
      <div className="cmd-log" aria-live="polite" aria-label="Command history">
        {shown.map((l) => (
          <div key={l.id} className={`cmd-line cmd-${l.kind}`}>{l.kind === 'cmd' ? `Command: ${l.text}` : l.text}</div>
        ))}
      </div>
      <div className="cmd-input-row">
        <button type="button" className="cmd-btn" onClick={onClose} aria-label="Close the command line" title="Close the command line">
          <Icon name="close" size={12} />
        </button>
        <button
          type="button"
          className="cmd-btn"
          onClick={() => setExpanded((x) => !x)}
          aria-label={expanded ? 'Show fewer history lines' : 'Show more history lines'}
          aria-expanded={expanded}
          title={expanded ? 'Fewer lines' : 'More lines'}
        >
          <Icon name={expanded ? 'chevronDown' : 'chevronUp'} size={12} />
        </button>
        <span className="cmd-prompt" aria-hidden="true">
          <Icon name="command" size={14} />
        </span>
        <input
          ref={inputRef}
          className="cmd-input"
          value={text}
          onChange={(e) => { setText(e.target.value); setSugIdx(0); hIdx.current = -1; }}
          onKeyDown={onKeyDown}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          placeholder={ctx.workspace === 'draft' && ctx.draft.running ? ctx.draft.prompt : 'Type a command (HELP lists them)'}
          aria-label="Command"
          spellCheck={false}
          autoComplete="off"
          role="combobox"
          aria-expanded={sugs.length > 0}
          aria-controls="cmd-sugs"
          aria-autocomplete="list"
        />
        {sugs.length > 0 && (
          <ul className="cmd-sugs" id="cmd-sugs" role="listbox">
            {sugs.map((s, i) => (
              <li
                key={s.value}
                role="option"
                aria-selected={i === sel}
                className={i === sel ? 'on' : ''}
                onMouseDown={(e) => { e.preventDefault(); setText(s.value); setSugIdx(0); }}
              >
                <span className="sug-label">{s.label}</span>
                <span className="sug-help">{s.help}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
