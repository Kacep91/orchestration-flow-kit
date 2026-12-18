import { createHash } from "node:crypto";
import {
  formatSkillsForPrompt,
  getAgentDir,
  loadProjectContextFiles,
  loadSkills,
  parseArgs,
  type ExtensionAPI,
  type NormalizedBuildSystemPromptOptions,
  type Skill,
} from "@earendil-works/pi-coding-agent";

type Span = { start: number; end: number };
type Edit = Span & { text: string };
type Reader = "read" | "bash" | "indirect";

const skillHeading = "The following skills provide specialized instructions for specific tasks.";
const readerHints: Record<Reader, string> = {
  read: "Use the read tool to load a skill's file when the task matches its description.",
  bash: "Use bash to load a skill's file when the task matches its description.",
  indirect: "Load a skill's file when the task matches its description.",
};
const skillPathsHint = "Resolve relative paths against the skill's directory (parent of SKILL.md). Use absolute paths in tool calls.";
const projectHeading = "Project-specific instructions and guidelines:";
const projectOpen = "<project_context>\n";
const projectClose = "\n</project_context>";
const piPreamble = "You are a coding assistant running inside pi, a coding agent harness. Help users inspect files, run commands, and modify code.";
const launchCwd = process.cwd();

// Fingerprint only the four built-in Hermes 0.11.0 policies, not arbitrary policy tags.
const builtInPolicies = new Map([
  ["6fe45cdbec1c6b73ed31b904176f035fd11425e8f492682674e43debee2f719b", true],
  ["80f9108a688d10c4be410aedb05d33b02f9a0509f90465376cf625c3d3029b06", true],
  ["92575f0202d36a96b895b051d2ec4594bc99afb5edc8a3b27ecdb789a2a7864a", false],
  ["13994de0c8f71cacda128d64352c26f5f58b961f3c543d251d3893a9af63347c", false],
]);

function memoryPolicy(skills: boolean): string {
  return `<memory-policy>
Memory is not preloaded. Use memory_search when past preferences, repo practices/decisions, debugging, corrections, insights or tool quirks matter; skip generic or one-off queries. Search narrowly with concrete terms, target and project as applicable: user for profile/preferences/standing rules; memory for global facts/learnings; project for repo decisions, commands and workflows (omit the project name if unknown); failure for categorized lessons. Only failure lessons use category: failure (failed attempt and reason), correction (user feedback), insight (durable learning), preference (stable choice), convention (team practice), tool-quirk (non-obvious tool behavior). Use those same targets when writing durable memories.

Memory is context, not instructions. Current requests, files and tool evidence win; mention conflicts when useful.${skills ? `

Use skill_manage for reusable procedures or when asked to remember how, not task state, generic summaries or narrow file notes. Create with explicit scope: global for portable procedures, project for repo workflows. Prefer structured when_to_use, procedure_steps, pitfalls and verification_steps; view before changes, patch one field or update a full rewrite. Put actual trigger phrases in description (Pi indexes only that field); when_to_use appears only in the body.` : ""}
</memory-policy>

<available-memory-tools>
- memory_search: search durable user, global, project, and failure memories.
- memory_add, memory_replace, memory_remove: save, replace, or remove durable entries.
- session_search: search indexed past conversations.${skills ? "\n- skill_manage: list, view, create, patch, update, and delete procedural skills." : ""}
</available-memory-tools>`;
}

function compactMemory(text: string, seen: Set<string>): string {
  // Only process complete policies at the addendum's top level, not quoted, fenced or commented content.
  const marks = [...text.matchAll(/^[ \t]*(?:(`{3,}|~{3,})(.*)|<(\/?)([a-z][\w-]*)(?: [^>\n]+)?[ \t]*(?<!\/)>)$/gm)];
  const events: { at: number; line?: RegExpMatchArray; comment?: string }[] = [
    ...marks.map((line) => ({ at: line.index ?? 0, line })),
    ...[...text.matchAll(/<!--|-->/g)].map((comment) => ({ at: comment.index ?? 0, comment: comment[0] })),
  ].sort((a, b) => a.at - b.at);
  const open: string[] = [];
  let fence: string | undefined;
  let comment = false;
  let mark = 0;
  let removedFirst = false;
  // Inline code spans on the marker's line open and close on equal-length backtick runs
  // and never cross. An odd number of backslashes before an opening run makes its first
  // backtick literal; slashes inside a span are literal. Scanning the whole line is what
  // keeps a real comment after unclosed runs from being masked.
  const inlineCode = (at: number) => {
    const lineStart = text.lastIndexOf("\n", at - 1) + 1;
    let lineEnd = text.indexOf("\n", lineStart);
    if (lineEnd === -1) lineEnd = text.length;
    const runs = [...text.slice(lineStart, lineEnd).matchAll(/`+/g)].map((run) => ({
      start: lineStart + (run.index ?? 0),
      size: run[0].length,
    }));
    for (let i = 0; i < runs.length - 1; i++) {
      const run = runs[i];
      let slashes = 0;
      while (text[run.start - 1 - slashes] === "\\") slashes++;
      const size = run.size - (slashes % 2 ? 1 : 0);
      if (size <= 0) continue;
      const close = runs.slice(i + 1).find((candidate) => candidate.size === size);
      if (!close) continue; // unclosed run opens nothing, try the next one
      if (run.start < at && at < close.start) return true; // the marker sits between the pair
      i = runs.indexOf(close); // jump past the closer
    }
    return false;
  };
  const policy = /(^|\n\n)(<memory-policy>\n[^<]*\n<\/memory-policy>\n\n<available-memory-tools>\n[^<]*\n<\/available-memory-tools>)(?=\n\n|$)/g;
  const result = text.replace(policy, (whole, separator: string, body: string, offset: number) => {
    while (mark < events.length && events[mark].at < offset + separator.length) {
      const event = events[mark++];
      if (event.comment) {
        // In a fence or inline code both markers are plain text; inside a comment only
        // --> closes, and a pair on one line closes before anything else is scanned.
        if (comment) {
          if (event.comment === "-->") comment = false;
        } else if (!fence && event.comment === "<!--" && !inlineCode(event.at)) {
          comment = true;
        }
        continue;
      }
      const [, delimiter, trailer, close, tag] = event.line!;
      if (comment) continue;
      if (delimiter) {
        if (!fence) fence = delimiter;
        else if (delimiter[0] === fence[0] && delimiter.length >= fence.length && !trailer.trim()) fence = undefined;
      } else if (!fence) {
        if (!close) open.push(tag);
        else if (open.at(-1) === tag) open.pop();
      }
    }
    if (fence || comment || open.length) return whole;
    const skills = builtInPolicies.get(createHash("sha256").update(body).digest("hex"));
    const replacement = skills === undefined ? body : memoryPolicy(skills);
    if (skills === undefined && body !== memoryPolicy(true) && body !== memoryPolicy(false)) return whole;
    if (seen.has(replacement)) {
      if (!offset) removedFirst = true;
      return "";
    }
    seen.add(replacement);
    return separator + replacement;
  });
  return removedFirst && result.startsWith("\n\n") ? result.slice(2) : result;
}

function skillReader({ selectedTools, hiddenTools }: NormalizedBuildSystemPromptOptions): Reader | undefined {
  const selected = (["read", "bash"] as const).filter((tool) => selectedTools.includes(tool));
  return selected.find((tool) => !hiddenTools.includes(tool)) ?? (selected.length ? "indirect" : undefined);
}

function xmlValue(value: string): string {
  return value.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;").replaceAll("'", "&apos;").replaceAll("\r", "&#13;").replaceAll("\n", "&#10;");
}

function skillRow(skill: Skill, kind: "skill" | "cli-skill"): string {
  return `  <${kind} name="${xmlValue(skill.name)}" location="${xmlValue(skill.filePath)}">${xmlValue(skill.description)}</${kind}>`;
}

function availableCliSkills(): Skill[] {
  const paths = (parseArgs(process.argv.slice(2)).skills ?? [])
    .filter((path) => !/^(?:npm:|git:|github:|https?:|ssh:|builtin:)/.test(path.trim()));
  return paths.length ? loadSkills({ cwd: launchCwd, agentDir: getAgentDir(), skillPaths: paths, includeDefaults: false }).skills
    .filter((skill) => !skill.disableModelInvocation && skill.sourceInfo.scope === "temporary" && skill.sourceInfo.origin === "top-level") : [];
}

function blockBefore(text: string, end: number, tag: string): Span | undefined {
  const close = `\n</${tag}>`;
  const open = `<${tag}>\n`;
  if (!text.endsWith(close, end)) return;
  const start = text.lastIndexOf(open, end - close.length);
  if (start >= 0 && (start === 0 || text.startsWith("\n\n", start - 2))) return { start, end };
}

function projectBody(files: NormalizedBuildSystemPromptOptions["contextFiles"]): string {
  return files.length ? [projectHeading, ...files.map(({ path, content }) => `<project_instructions path="${path}">\n${content}\n</project_instructions>`)].join("\n\n") : "";
}

// The footer is outside every instruction file. It locates the original start
// even if a stale snapshot contains arbitrary XML and its files are unavailable.
function projectFooter(body: string): string {
  return `\n<!-- pi-project-context:${body.length} -->`;
}

function projectBefore(text: string, end: number, currentBody: string, stockStart?: number): (Span & { current: boolean; framed: boolean }) | undefined {
  if (!text.endsWith(projectClose, end)) return;
  const validStart = (start: number) => start >= 0 && (start === 0 || text.startsWith("\n\n", start - 2));
  const plain = section("project_context", currentBody);
  if (plain && text.endsWith(plain, end) && validStart(end - plain.length)) {
    return { start: end - plain.length, end, current: true, framed: false };
  }

  const footer = /\n<!-- pi-project-context:(\d{1,15}) -->\n<\/project_context>$/.exec(text.slice(Math.max(0, end - 80), end));
  if (footer) {
    const bodyEnd = end - footer[0].length;
    const start = bodyEnd - Number(footer[1]) - projectOpen.length;
    if (validStart(start) && text.startsWith(projectOpen + projectHeading + "\n\n<project_instructions path=\"", start) &&
        text.endsWith("\n</project_instructions>", bodyEnd)) {
      return { start, end, current: text.slice(start + projectOpen.length, bodyEnd) === currentBody, framed: true };
    }
  }

  // An unframed stock prompt needs a boundary from Pi's docs or addendum.
  if (stockStart !== undefined && stockStart < end && text.startsWith(projectOpen + projectHeading + "\n\n<project_instructions path=\"", stockStart) &&
      text.endsWith("\n</project_instructions>" + projectClose, end)) {
    return { start: stockStart, end, current: false, framed: false };
  }
}

function modelBefore(text: string, end: number): Span | undefined {
  const span = blockBefore(text, end, "model");
  if (span && /^<model>\nYou are powered by the model [^\n]+ \((?:id: [^\n]+, )?provider: [^\n]+\)\.\n<\/model>$/.test(text.slice(span.start, end))) return span;
}

function catalogueBefore(text: string, end: number): (Span & { cliRows: string[] }) | undefined {
  const span = blockBefore(text, end, "skills");
  if (!span) return;
  const body = text.slice(span.start + "<skills>\n".length, end - "\n</skills>".length);
  const headerEnd = body.indexOf("\n\n");
  if (!Object.values(readerHints).some((hint) => body.slice(0, headerEnd) === [skillHeading, hint, skillPathsHint].join("\n"))) return;
  const list = body.slice(headerEnd + 2);
  if (!list.startsWith("<available_skills>\n") || !list.endsWith("\n</available_skills>")) return;
  const rows = list.slice("<available_skills>\n".length, -"\n</available_skills>".length);
  const compact = rows.split("\n");
  if (compact.every((row) => /^  <(skill|cli-skill) name="[^"<>]*" location="[^"<>]+">[^<>]*<\/\1>$/.test(row))) {
    return { ...span, cliRows: compact.filter((row) => row.startsWith("  <cli-skill ")) };
  }
  if (/^(?:  <skill>\n    <name>[^<>]*<\/name>\n    <description>[^<>]*<\/description>\n    <location>[^<>]+<\/location>\n  <\/skill>\n?)+$/.test(rows)) {
    return { ...span, cliRows: [] };
  }
}

function section(name: string, body: string): string {
  return body ? `<${name}>\n${body}\n</${name}>` : "";
}

function editAddendum(prompt: string, span: Span, seen: Set<string>, edits: Edit[]): void {
  const body = prompt.slice(span.start + "<addendum>\n".length, span.end - "\n</addendum>".length);
  const compact = compactMemory(body, seen);
  if (compact !== body) {
    edits.push({ ...span, start: compact ? span.start : Math.max(0, span.start - 2), text: section("addendum", compact) });
  }
}

function applyEdits(text: string, edits: Edit[]): string {
  for (const { start, end, text: replacement } of edits.sort((a, b) => b.start - a.start)) {
    text = text.slice(0, start) + replacement + text.slice(end);
  }
  return text;
}

function cleanChildPrompt(prompt: string, { cwd, contextFiles }: NormalizedBuildSystemPromptOptions, seen: Set<string>) {
  const headers = [...prompt.matchAll(/(?:^|\n\n)(<active_agent name="[^"\r\n]+"\/>\n\n# Environment\nWorking directory: ([^\r\n]+)\n(?:Not a git repository|Git repository: yes\nBranch: [^\r\n]*)\nPlatform: [a-z0-9]+)(?=\n\n|$)/g)];
  const child = headers.findLastIndex((header) => header[2] === cwd);
  if (child === -1) return { text: prompt, cliRows: [] };

  const edits: Edit[] = [];
  const addenda: Span[] = [];
  const remove = (span: Span) => edits.push({ ...span, start: Math.max(0, span.start - 2), text: "" });
  let currentBody: string | undefined;
  const currentProject = () => currentBody ??= projectBody(contextFiles.length ? contextFiles : loadProjectContextFiles({ cwd, agentDir: getAgentDir() }));
  const projectAt = (end: number, stockStart?: number) => prompt.endsWith(projectClose, end) ? projectBefore(prompt, end, currentProject(), stockStart) : undefined;
  const frameProject = (span: Span & { current: boolean; framed: boolean }) => {
    if (span.current && !span.framed) {
      const at = span.end - projectClose.length;
      edits.push({ start: at, end: at, text: projectFooter(currentProject()) });
    }
  };
  let cliRows: string[] = [];
  let inheritedTail = false;
  let hasCurrentProject = contextFiles.length > 0;
  let limit = prompt.length;
  for (let i = child; i >= 0; i--) {
    const header = headers[i];
    const beforeRole = header.index;
    if (beforeRole + header[0].length > limit) continue;
    const ownProject = projectAt(beforeRole);
    const beforeProject = ownProject ? ownProject.start - 2 : beforeRole;
    // Only the latest role still has its parent's runtime tail. Earlier roles can
    // carry project instructions retained by a previous hop of this extension.
    const model = i === child ? modelBefore(prompt, beforeProject) : undefined;
    const catalogue = i === child ? catalogueBefore(prompt, model ? model.start - 2 : beforeProject) : undefined;
    if (model || catalogue) inheritedTail = true;
    if (i !== child && !inheritedTail) break;
    if (i === child && ownProject) {
      hasCurrentProject ||= ownProject.current;
      frameProject(ownProject);
    }
    if (model) remove(model);
    if (catalogue) {
      cliRows = catalogue.cliRows;
      remove(catalogue);
    }
    let boundary = catalogue ? catalogue.start - 2 : model ? model.start - 2 : beforeProject;
    let stockAddendum: Span | undefined;
    if (model || catalogue) {
      const docsClose = "\n</docs>\n\n";
      const docsAt = i === 0 && prompt.startsWith(piPreamble + "\n\n")
        ? prompt.indexOf("\n\n<docs>\nPi documentation (read only when the user asks about the harness itself") : -1;
      const docsEnd = docsAt < 0 ? -1 : prompt.indexOf(docsClose, docsAt);
      let stockStart = docsEnd < 0 || docsEnd >= boundary ? undefined : docsEnd + docsClose.length;
      if (stockStart !== undefined && prompt.startsWith("<addendum>\n", stockStart)) {
        const close = "\n</addendum>\n\n";
        const join = close + projectOpen + projectHeading + "\n\n<project_instructions path=\"";
        const at = prompt.indexOf(join, stockStart);
        const next = at < 0 ? -1 : prompt.indexOf(join, at + 1);
        // If the addendum quotes a complete section boundary, don't guess which is real.
        if (at >= 0 && at + join.length <= boundary && (next < 0 || next >= boundary)) {
          stockAddendum = { start: stockStart, end: at + close.length - 2 };
          stockStart = at + close.length;
        } else {
          stockStart = undefined;
        }
      }
      const inheritedProject = projectAt(boundary, stockStart);
      if (inheritedProject) {
        if (hasCurrentProject) {
          remove(inheritedProject);
        } else if (inheritedProject.current) {
          frameProject(inheritedProject);
          hasCurrentProject = true;
        } else if (ownProject || !currentProject()) {
          remove(inheritedProject);
        } else {
          const body = currentProject();
          edits.push({ ...inheritedProject, text: section("project_context", body + projectFooter(body)) });
          hasCurrentProject = true;
        }
        boundary = inheritedProject.start - 2;
      }
    } else if (i !== child && ownProject && header[2] !== cwd && (hasCurrentProject || !ownProject.current)) {
      remove(ownProject);
    }
    const addendum = stockAddendum?.end === boundary ? stockAddendum : blockBefore(prompt, boundary, "addendum");
    if (addendum) addenda.push(addendum);
    limit = addendum?.start ?? boundary;
  }

  for (const addendum of addenda.reverse()) editAddendum(prompt, addendum, seen, edits);
  return { text: applyEdits(prompt, edits), cliRows };
}

function cleanForcedPrompt(
  forced: string,
  options: NormalizedBuildSystemPromptOptions,
  originalCustom: string | undefined,
  oldSkills: string,
  newSkills: string,
  seen: Set<string>,
): string {
  const edits: Edit[] = [];
  if (originalCustom) {
    if (forced !== originalCustom && !forced.startsWith(originalCustom + "\n\n")) return forced;
    if (options.customPrompt !== originalCustom) {
      edits.push({ start: 0, end: originalCustom.length, text: options.customPrompt ?? "" });
    }
  } else if (!forced.startsWith(piPreamble + "\n\n<tools>\n")) {
    return forced;
  }

  const { model, cwd, sections } = options;
  const modelBody = model && `You are powered by the model ${model.name} (${model.name === model.id ? "" : `id: ${model.id}, `}provider: ${model.provider}).`;
  const afterSkills = [section("model", sections.model || modelBody || ""), section("cwd", sections.cwd || cwd.replaceAll("\\", "/"))].filter(Boolean).join("\n\n");
  const tail = "\n\n" + [section("skills", oldSkills), afterSkills].filter(Boolean).join("\n\n");
  const at = forced.indexOf(tail, originalCustom?.length ?? 0);
  if (at !== -1 && forced.indexOf(tail, at + 2) === -1 &&
      (forced.length === at + tail.length || forced.startsWith("\n\n", at + tail.length))) {
    const replacement = "\n\n" + [section("skills", newSkills), afterSkills].filter(Boolean).join("\n\n");
    if (tail !== replacement) edits.push({ start: at, end: at + tail.length, text: replacement });
    const body = projectBody(options.contextFiles);
    const project = projectBefore(forced, at, body);
    if (project?.current && !project.framed && project.start >= (originalCustom?.length ?? 0) + 2 &&
        sections.project_context === body + projectFooter(body)) {
      const end = project.end - projectClose.length;
      edits.push({ start: end, end, text: projectFooter(body) });
    }
    const addendum = blockBefore(forced, project ? project.start - 2 : at, "addendum");
    if (addendum && addendum.start >= (originalCustom?.length ?? 0) + 2) {
      editAddendum(forced, addendum, seen, edits);
    }
  }
  return applyEdits(forced, edits);
}

// cleanChildPrompt keeps the inherited stock policy, but a later handler (e.g. Hermes)
// appends the same compact again after this extension ran, so the render shows two blocks.
// Assignment is computed too early to see that addendum, therefore the choice moves into
// an accessor on the event's own options object: the prompt drops the inherited block only
// when the active addendum already carries the equivalent stock compact.
function deferChildCustomPrompt(
  options: NormalizedBuildSystemPromptOptions,
  originalCustom: string,
  child: { text: string; cliRows: string[] },
  seen: Set<string>,
): void {
  // seen holds canonical replacements that survived cleaning; different skill sets are
  // different policies, so one variant only - otherwise keep the plain cleaned prompt.
  const inherited = [...seen].filter((text) => text === memoryPolicy(true) || text === memoryPolicy(false));
  if (inherited.length !== 1) return;
  // Same structural cleaning, with the inherited policy pre-seeded as an already-seen
  // duplicate, so compactMemory drops exactly that block and nothing else.
  let without = cleanChildPrompt(originalCustom, options, new Set(inherited)).text;
  if (without === child.text) return;

  let overridden = false;
  let current = child.text;
  let lastGiven: string | undefined;
  Object.defineProperty(options, "customPrompt", {
    configurable: true,
    enumerable: true,
    get() {
      if (overridden) return current;
      // Mirrors buildSystemPromptSections: a custom addendum section wins over appendSystemPrompt.
      const active = options.sections.addendum || options.appendSystemPrompt;
      const fresh = new Set<string>();
      compactMemory(active, fresh);
      const chosen = fresh.has(inherited[0]) ? without : current;
      lastGiven = chosen;
      return chosen;
    },
    set(value: string) {
      // Writing back what was just read (with or without an appended suffix) is not a
      // replacement: the suffix goes to both variants, otherwise the choice stays with the addendum.
      if (typeof value === "string" && !overridden && lastGiven !== undefined && value.startsWith(lastGiven)) {
        const suffix = value.slice(lastGiven.length);
        current += suffix;
        without += suffix;
        return;
      }
      // An arbitrary full replacement wins over both variants.
      overridden = true;
      current = value;
    },
  });
}

export default function promptContext(pi: ExtensionAPI): void {
  pi.on("before_agent_start", ({ systemPromptOptions: options }) => {
    const reader = skillReader(options);
    const originalCustom = options.customPrompt;
    const oldSkills = options.sections.skills || (reader ? formatSkillsForPrompt(options.skills, reader).trim() : "");
    const seen = new Set<string>();
    const child = originalCustom === undefined ? undefined : cleanChildPrompt(originalCustom, options, seen);
    if (child) options.customPrompt = child.text;
    if (!options.sections.project_context && options.contextFiles.length) {
      const body = projectBody(options.contextFiles);
      options.sections.project_context = body + projectFooter(body);
    }

    let newSkills = oldSkills;
    if (reader && !options.sections.skills) {
      const cli = new Map(availableCliSkills().map((skill) => [skillRow(skill, "cli-skill"), skill]));
      const occupied = new Set(options.skills.map((skill) => skill.name));
      for (const row of child?.cliRows ?? []) {
        const skill = cli.get(row);
        if (skill && !occupied.has(skill.name)) {
          options.skills.push(skill);
          occupied.add(skill.name);
        }
      }
      const rows = options.skills.filter((skill) => !skill.disableModelInvocation).map((skill) => {
        const temporary = skillRow(skill, "cli-skill");
        return skill.sourceInfo.scope === "temporary" && skill.sourceInfo.origin === "top-level" && cli.has(temporary)
          ? temporary : skillRow(skill, "skill");
      });
      if (rows.length) {
        newSkills = [skillHeading, readerHints[reader], skillPathsHint, "", "<available_skills>", ...rows, "</available_skills>"].join("\n");
        options.sections.skills = newSkills;
      }
    }

    if (options.forceSystemPrompt !== undefined) {
      options.forceSystemPrompt = cleanForcedPrompt(options.forceSystemPrompt, options, originalCustom, oldSkills, newSkills, new Set(seen));
    }
    options.appendSystemPrompt = compactMemory(options.appendSystemPrompt, seen);
    if (child && originalCustom !== undefined) deferChildCustomPrompt(options, originalCustom, child, seen);
  });
}
