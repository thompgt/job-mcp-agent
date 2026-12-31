"use client";

import { useEffect, useRef, useState } from "react";
import { Download, Printer, SlidersHorizontal, Sparkles } from "lucide-react";

import {
  api,
  ApiError,
  type ExportFormat,
  type TailoredResume,
  type TailoringDecision,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Badge, Input, Label, Select, Spinner, Textarea } from "@/components/ui/primitives";

const KIND_LABEL: Record<TailoringDecision["kind"], string> = {
  reorder: "Reorder",
  trim: "Leave out",
  add_skill: "Add skill",
  respell: "Respell",
  reword: "Reword",
};

export function TailorStep({
  jobId,
  jobTitle,
  resumeId,
  tailored,
  onTailored,
}: {
  jobId: string | null;
  jobTitle: string | null;
  resumeId: string | null;
  tailored: TailoredResume | null;
  onTailored: (tailored: TailoredResume) => void;
}) {
  const [posting, setPosting] = useState("");
  const [title, setTitle] = useState("");
  const [pages, setPages] = useState("1");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [localModel, setLocalModel] = useState(false);

  useEffect(() => {
    api
      .health()
      .then((h) => setLocalModel(h.llm_available))
      .catch(() => setLocalModel(false));
  }, []);

  async function run(label: string, action: () => Promise<void>) {
    setBusy(label);
    setError(null);
    setNote(null);
    try {
      await action();
    } catch (e) {
      setError(e instanceof ApiError ? e.full : "Something went wrong.");
    } finally {
      setBusy(null);
    }
  }

  // A pasted posting wins, so that pasting one after picking a role does
  // what it looks like it does.
  const pasted = posting.trim();
  const ready = Boolean(resumeId && (pasted || jobId));

  const tailor = () =>
    run("Comparing your resume with the job…", async () => {
      onTailored(
        await api.tailor({
          ...(pasted ? { job_description: pasted, title } : { job_id: jobId }),
          resume_id: resumeId,
          pages: pages ? Number(pages) : null,
        }),
      );
    });

  const answer = (id: string, accepted: boolean) =>
    run("Updating…", async () => {
      if (!tailored) return;
      const update = await api.updateTailored(tailored.id, {
        [accepted ? "accept" : "reject"]: [id],
      });
      onTailored(update.tailored);
    });

  const suggest = () =>
    run("Rewording bullets with your local model. This can take a few minutes…", async () => {
      if (!tailored) return;
      const update = await api.suggestRewrites(tailored.id);
      onTailored(update.tailored);
      const checks = update.rewrite_checks ?? [];
      const usable = checks.filter((c) => c.usable && c.proposed !== c.original).length;
      setNote(
        `${usable} of ${checks.length} rewordings passed the checks. ` +
          "Each is listed below and used only if you accept it.",
      );
    });

  return (
    <Card>
      <CardHeader>
        <CardTitle>3. Tailor your resume</CardTitle>
        <CardDescription>
          Puts what the job asks for first. You decide on every change, and your original is never
          altered.
        </CardDescription>
      </CardHeader>

      <CardContent className="space-y-4">
        {jobTitle && !pasted ? (
          <p className="text-sm">
            Selected role: <span className="font-medium">{jobTitle}</span>
          </p>
        ) : null}

        <div className="space-y-1.5">
          <Label htmlFor="posting">
            {jobId ? "Or paste a different job description" : "Paste a job description"}
          </Label>
          <Textarea
            id="posting"
            value={posting}
            onChange={(e) => setPosting(e.target.value)}
            placeholder="The full text of the posting"
          />
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          {pasted ? (
            <div className="space-y-1.5">
              <Label htmlFor="posting-title">Job title</Label>
              <Input
                id="posting-title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Optional"
              />
            </div>
          ) : null}
          <div className="space-y-1.5">
            <Label htmlFor="pages">Length</Label>
            <Select id="pages" value={pages} onChange={(e) => setPages(e.target.value)}>
              <option value="1">One page</option>
              <option value="2">Two pages</option>
              <option value="">Keep everything</option>
            </Select>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <Button onClick={tailor} disabled={busy !== null || !ready}>
            <SlidersHorizontal aria-hidden />
            Tailor my resume
          </Button>
          {!ready ? (
            <span className="text-sm text-muted-foreground">
              {resumeId ? "Pick a role above or paste one." : "Parse a resume first."}
            </span>
          ) : null}
          {busy ? <Spinner label={busy} /> : null}
        </div>

        {error ? <Alert title="Could not tailor the resume">{error}</Alert> : null}
        {note ? <Alert tone="info">{note}</Alert> : null}

        {tailored ? (
          <>
            <Coverage tailored={tailored} />
            <Decisions
              decisions={tailored.decisions ?? []}
              disabled={busy !== null}
              onAnswer={answer}
            />
            {localModel ? (
              <Button variant="outline" size="sm" onClick={suggest} disabled={busy !== null}>
                <Sparkles aria-hidden />
                Suggest rewording
              </Button>
            ) : null}
            <Preview tailored={tailored} onError={setError} />
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}

function Coverage({ tailored }: { tailored: TailoredResume }) {
  const shown = new Set(tailored.shown_terms ?? []);
  const terms = (tailored.key_terms ?? []).filter((t) => t.kind !== "responsibility");
  const percent = (value = 0) => `${Math.round(value * 100)}%`;
  const before = percent(tailored.coverage_before);
  const after = percent(tailored.coverage_after);

  return (
    <section className="space-y-2 rounded-lg border p-4" aria-label="Key terms">
      <p className="text-sm font-medium">
        {terms.length === 0
          ? "No key terms were found in this posting."
          : `Your resume shows ${after} of what this job asks for${
              before === after ? "" : ` (${before} before leaving bullets out)`
            }`}
      </p>
      <ul className="flex flex-wrap gap-1.5">
        {terms.map((t) => (
          <li key={t.term} title={t.source_quote}>
            <Badge variant={shown.has(t.term) ? "match" : "gap"}>
              {t.term}
              {t.requirement === "required" ? " · required" : ""}
              <span className="sr-only">{shown.has(t.term) ? ", shown" : ", not shown"}</span>
            </Badge>
          </li>
        ))}
      </ul>
      {(tailored.gaps ?? []).length ? (
        <p className="text-sm text-muted-foreground">
          Not on your resume: {(tailored.gaps ?? []).join(", ")}. If you have one of these, add it
          to your resume and parse it again.
        </p>
      ) : null}
      <p className="text-xs text-muted-foreground">
        About {(tailored.estimated_pages ?? 0).toFixed(1)} pages
        {tailored.fits ? "." : ", longer than you asked for. Accept more cuts or allow more pages."}
      </p>
    </section>
  );
}

function Decisions({
  decisions,
  disabled,
  onAnswer,
}: {
  decisions: TailoringDecision[];
  disabled: boolean;
  onAnswer: (id: string, accepted: boolean) => void;
}) {
  if (decisions.length === 0) {
    return <Alert tone="info">Nothing to change: your resume already suits this job.</Alert>;
  }
  // New claims come first, because they are the ones that need reading.
  const isNew = (d: TailoringDecision) => d.kind === "add_skill" || d.kind === "reword";
  const ordered = [...decisions.filter(isNew), ...decisions.filter((d) => !isNew(d))];
  return (
    <section className="space-y-3" aria-label="Suggested changes">
      <p className="text-sm text-muted-foreground">
        Ticked changes are used. New skills and new wording start unticked, so read them first.
      </p>
      <ul className="space-y-3">
        {ordered.map((d) => (
          <li key={d.id} className="space-y-2 rounded-lg border p-4 text-sm">
            <label className="flex items-start gap-3">
              <input
                type="checkbox"
                checked={d.accepted}
                disabled={disabled}
                onChange={(e) => onAnswer(d.id, e.target.checked)}
                className="mt-0.5 size-4 shrink-0 rounded border-input"
              />
              <span>
                <span className="font-medium">{KIND_LABEL[d.kind]}</span>{" "}
                <span className="text-muted-foreground">in {d.entry || d.section}</span>
                <span className="block text-muted-foreground">{d.reason}</span>
              </span>
            </label>
            <Change decision={d} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function Change({ decision: { kind, section, before = [], after = [] } }: { decision: TailoringDecision }) {
  if (kind === "reorder") {
    const inline = section === "skills" || before.length > 8;
    return (
      <div className="grid gap-3 pl-7 sm:grid-cols-2">
        {[
          { label: "Before", items: before },
          { label: "After", items: after },
        ].map(({ label, items }) => (
          <div key={label}>
            <p className="text-xs font-medium text-muted-foreground">{label}</p>
            {inline ? (
              <p>{items.join(section === "skills" ? ", " : " / ")}</p>
            ) : (
              <ol className="list-inside list-decimal space-y-1">
                {items.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ol>
            )}
          </div>
        ))}
      </div>
    );
  }
  return (
    <div className="space-y-1 pl-7">
      {before.map((text) => (
        <p key={text}>
          <del className="text-muted-foreground">{text}</del>
        </p>
      ))}
      {after.map((text) => (
        <p key={text}>
          <ins className="no-underline">{text}</ins>
        </p>
      ))}
    </div>
  );
}

function Preview({
  tailored,
  onError,
}: {
  tailored: TailoredResume;
  onError: (message: string | null) => void;
}) {
  const frame = useRef<HTMLIFrameElement>(null);
  const [page, setPage] = useState("");

  useEffect(() => {
    let current = true;
    api
      .exportTailored(tailored.id, "html")
      .then(({ blob }) => blob.text())
      .then((text) => {
        if (current) setPage(text);
      })
      .catch((e) => {
        if (current) onError(e instanceof ApiError ? e.full : "The preview could not be loaded.");
      });
    return () => {
      current = false;
    };
  }, [tailored, onError]);

  async function download(format: ExportFormat) {
    onError(null);
    try {
      const { blob, filename } = await api.exportTailored(tailored.id, format);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      onError(e instanceof ApiError ? e.full : "The download failed.");
    }
  }

  return (
    <section className="space-y-3" aria-label="Tailored resume">
      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={() => download("docx")}>
          <Download aria-hidden />
          Word
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={!page}
          onClick={() => frame.current?.contentWindow?.print()}
        >
          <Printer aria-hidden />
          Print or save as PDF
        </Button>
        <Button size="sm" variant="outline" onClick={() => download("markdown")}>
          <Download aria-hidden />
          Markdown
        </Button>
        <Button size="sm" variant="outline" onClick={() => download("html")}>
          <Download aria-hidden />
          HTML
        </Button>
      </div>
      {/* No allow-scripts: the frame shows text that came from a file. The
          other two let the button above print it. */}
      <iframe
        ref={frame}
        title="Tailored resume preview"
        srcDoc={page}
        sandbox="allow-same-origin allow-modals"
        className="h-[36rem] w-full rounded-lg border bg-white"
      />
    </section>
  );
}
