/**
 * Console builder (spec §11): file tree, code editor, assistant chat, inline
 * check results and capability diff, live preview in the sandbox and
 * "request review".
 *
 * Every save is a commit with the signed-in person as author (spec principle
 * 8). Saves use optimistic concurrency (`base_commit_id`): if the CLI or the
 * builder MCP server committed in the meantime, the server answers 409 and
 * the person reloads instead of overwriting someone else's change.
 *
 * The preview runs the draft in exactly the runner's sandbox (same iframe
 * attributes, same bridge and gateway RPC). The control plane's preview
 * release is bound to demo data, so a draft never reaches production data
 * before review.
 */
import { createFetchTransport } from "@papaia-studio/sdk/bridge";
import { lazy, type ReactNode, Suspense, useEffect, useId, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";

import { useApi, useConfig, useCsrfToken, useFetchImpl } from "../../api/context";
import { useRead, useWrite } from "../../api/queries";
import type { Draft, FileContent, Preview } from "../../api/types";
import { Button } from "../../components/Button";
import { ConfirmDialog, Dialog } from "../../components/Dialog";
import { Alert, ErrorState, LoadingBlock } from "../../components/Feedback";
import { TextField } from "../../components/Form";
import { Icon } from "../../components/Icon";
import { PageHeader } from "../../components/PageHeader";
import { Tabs } from "../../components/Tabs";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import { AppFrame } from "../runner/AppFrame";
import { BundleUrlError, bundleUrl } from "../runner/frame";
import { useFrameSource } from "../runner/frameToken";
import { ChangesPanel, ChecksPanel } from "./ChecksPanel";
import { ChatPanel, type Turn } from "./ChatPanel";
import { CodeEditor } from "./CodeEditor";
import { FileTree, isValidNewPath } from "./FileTree";
import { UploadDialog } from "../upload/UploadDialog";
import { BuildRulesDrawer } from "./BuildRules";
import { PublishDialog } from "./PublishDialog";
import { resumedSubmit } from "./submitResume";
import { ManifestSettings } from "./manifest/ManifestSettings";
import { MANIFEST_PATH } from "./manifest/model";
import { SCREENS_PATH } from "./simple/model";
import "./builder.css";

/** The simple workspace with the block runtime, in its own chunk: code-view drafts never load it. */
const SimpleWorkspace = lazy(async () => ({ default: (await import("./simple/SimpleWorkspace")).SimpleWorkspace }));

function PreviewPanel({ draft, preview }: { readonly draft: Draft; readonly preview: Preview }): ReactNode {
  const { t } = useI18n();
  const config = useConfig();
  const csrfToken = useCsrfToken();
  const fetchImpl = useFetchImpl();
  const toast = useToast();
  const api = useApi();
  // One information-flow frame per preview iframe (ADR-0030).
  const frame = useFrameSource(api, draft.app_slug, preview.release_id);
  const transport = useMemo(
    () => createFetchTransport({ endpoint: `${config.gatewayBase}/v1/rpc`, csrfToken, frame, ...(fetchImpl === undefined ? {} : { fetch: fetchImpl }) }),
    [config.gatewayBase, csrfToken, fetchImpl, frame],
  );
  let src: string | undefined;
  try {
    src = bundleUrl(config.usercontentOrigin, preview.bundle_path);
  } catch (error) {
    if (!(error instanceof BundleUrlError)) throw error;
  }
  if (src === undefined) {
    return <Alert tone="danger">{t("runner.bundleInvalid")}</Alert>;
  }
  return (
    <AppFrame
      key={preview.release_id}
      title={t("builder.previewFrame", { app: draft.app_name })}
      src={src}
      className="preview-frame"
      appContext={{ appId: draft.app_id, appSlug: draft.app_slug, version: preview.release_id }}
      transport={transport}
      host={{
        notify: ({ message }) => {
          toast.show(t("runner.appSays", { app: draft.app_name, message }), "info");
        },
      }}
    />
  );
}

interface EditorPaneProps {
  readonly draft: Draft;
  readonly file: FileContent;
  readonly goTo: { readonly line: number; readonly nonce: number } | undefined;
  readonly onDirtyChange: (dirty: boolean) => void;
  /**
   * Controlled mode for the manifest: its unsaved text lives in the
   * workspace so the settings form and this editor show the same buffer.
   * `undefined` means "no unsaved change".
   */
  readonly buffer?: { readonly value: string | undefined; readonly onChange: (value: string | undefined) => void };
}

/**
 * Editor and save form for one loaded file. Keyed by file and head commit by
 * the parent, so loading another file or a new head starts from fresh state.
 */
function EditorPane({ draft, file, goTo, onDirtyChange, buffer }: EditorPaneProps): ReactNode {
  const { t } = useI18n();
  const toast = useToast();
  const id = useId();
  const [own, setOwn] = useState(file.content ?? "");
  const content = buffer === undefined ? own : (buffer.value ?? file.content ?? "");
  const setContent = (value: string): void => {
    if (buffer === undefined) setOwn(value);
    else buffer.onChange(value === (file.content ?? "") ? undefined : value);
  };
  const [note, setNote] = useState("");
  const dirty = content !== (file.content ?? "");
  const binary = file.content === null;

  const save = useWrite("saveFile", {
    onSuccess: () => {
      setNote("");
      onDirtyChange(false);
      buffer?.onChange(undefined);
      toast.show(t("builder.saved"), "success");
    },
  });
  const doSave = (): void => {
    if (!dirty || save.isPending || binary) return;
    // The server requires a note for the audit trail; an empty field gets a plain default.
    const written = note.trim();
    save.mutate([draft.app_id, draft.id, file.path, { content, base_commit_id: draft.head_commit_id, note: written === "" ? t("builder.defaultNote", { path: file.path }) : written }]);
  };

  return (
    <section className="builder__pane builder__editor" aria-labelledby={`${id}-editor`}>
      <div className="builder__pane-head">
        <h2 id={`${id}-editor`} className="builder__path">
          <Icon name="file-code" />
          <span>{file.path}</span>
          {dirty ? <span className="builder__dirty">{t("studio.unsavedMark")}</span> : null}
        </h2>
      </div>
      {binary ? (
        <Alert tone="info">
          <p>{t("studio.binaryFile")}</p>
        </Alert>
      ) : (
        <CodeEditor
          path={file.path}
          value={content}
          label={t("builder.editorLabel", { path: file.path })}
          goTo={goTo}
          onSave={doSave}
          onChange={(value) => {
            setContent(value);
            if (buffer === undefined) onDirtyChange(value !== (file.content ?? ""));
          }}
        />
      )}
      <form
        className="builder__save"
        onSubmit={(e) => {
          e.preventDefault();
          doSave();
        }}
      >
        <TextField label={t("builder.commitNote")} value={note} onChange={setNote} maxLength={500} />
        <Button type="submit" variant="primary" icon="check" busy={save.isPending} disabled={!dirty || binary}>
          {t("builder.save")}
        </Button>
        {dirty ? (
          <Button
            variant="ghost"
            onClick={() => {
              setContent(file.content ?? "");
              onDirtyChange(false);
            }}
          >
            {t("studio.discard")}
          </Button>
        ) : null}
      </form>
      <p className="meta">{t("studio.saveShortcut")}</p>
      {save.isError ? <ErrorState error={save.error} triggered /> : null}
    </section>
  );
}

type SideTab = "assistant" | "checks" | "changes" | "preview";

function NewFileDialog({ draft, open, onClose, onCreated }: { readonly draft: Draft; readonly open: boolean; readonly onClose: () => void; readonly onCreated: (path: string) => void }): ReactNode {
  const { t } = useI18n();
  const [path, setPath] = useState("");
  const [error, setError] = useState<string | undefined>();
  const create = useWrite("saveFile", {
    onSuccess: () => {
      onCreated(path.trim());
      setPath("");
      onClose();
    },
  });
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t("studio.newFileTitle")}
      description={t("studio.newFileIntro")}
      size="sm"
      footer={
        <Button type="submit" form="new-file-form" variant="primary" busy={create.isPending}>
          {t("studio.create")}
        </Button>
      }
    >
      <form
        id="new-file-form"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          const p = path.trim();
          if (!isValidNewPath(p, draft.files.map((f) => f.path))) {
            setError(t("studio.pathInvalid"));
            return;
          }
          setError(undefined);
          create.mutate([draft.app_id, draft.id, p, { content: "", base_commit_id: draft.head_commit_id, note: t("builder.newFileNote", { path: p }) }]);
        }}
      >
        <TextField label={t("studio.path")} hint={t("studio.pathHint")} value={path} onChange={setPath} required error={error} maxLength={256} />
        {create.isError ? <ErrorState error={create.error} triggered /> : null}
      </form>
    </Dialog>
  );
}

function BuilderWorkspace({ draft }: { readonly draft: Draft }): ReactNode {
  const { t, relativeTime } = useI18n();
  const [params, setParams] = useSearchParams();
  const requested = params.get("file");
  const initial =
    (requested !== null && draft.files.some((f) => f.path === requested) ? requested : undefined) ??
    draft.files.find((f) => f.path === "index.html")?.path ??
    draft.files[0]?.path;
  const [selected, setSelected] = useState<string | undefined>(initial);
  const [dirty, setDirty] = useState(false);
  const [pendingSelect, setPendingSelect] = useState<{ readonly path: string; readonly line: number | null } | undefined>();
  const [goTo, setGoTo] = useState<{ readonly line: number; readonly nonce: number } | undefined>();
  const [side, setSide] = useState<SideTab>("assistant");
  const [preview, setPreview] = useState<Preview | undefined>();
  const [publishOpen, setPublishOpen] = useState(() => resumedSubmit(draft.id) !== undefined);
  const [newFileOpen, setNewFileOpen] = useState(false);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [rulesOpen, setRulesOpen] = useState(false);
  const [chat, setChat] = useState<readonly Turn[]>([]);
  const [center, setCenter] = useState<"settings" | "code">("code");
  // Unsaved manifest text, shared by the settings form and the code editor.
  const [manifestText, setManifestText] = useState<string | undefined>();
  const toast = useToast();
  const navigate = useNavigate();
  const hasManifest = draft.files.some((f) => f.path === MANIFEST_PATH);
  const isBlockApp = draft.files.some((f) => f.path === SCREENS_PATH);

  const file = useRead("readFile", [draft.app_id, draft.id, selected ?? ""], { enabled: selected !== undefined });
  const checks = useRead("publishPreview", [draft.app_id, draft.id]);
  const manifestFile = useRead("readFile", [draft.app_id, draft.id, MANIFEST_PATH], { enabled: hasManifest });
  const saveManifest = useWrite("saveFile", {
    onSuccess: () => {
      setManifestText(undefined);
      toast.show(t("builder.saved"), "success");
    },
  });
  // Any unsaved change: the open file or the manifest buffer.
  const unsaved = dirty || manifestText !== undefined;

  // Unsaved changes survive neither reloads nor navigation; warn before leaving.
  useEffect(() => {
    if (!unsaved) return undefined;
    const warn = (event: BeforeUnloadEvent): void => {
      event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("beforeunload", warn);
    };
  }, [unsaved]);

  const startPreview = useWrite("preview", {
    onSuccess: (result) => {
      setPreview(result);
      setSide("preview");
    },
  });

  const open = (path: string, line: number | null): void => {
    setCenter("code");
    setSelected(path);
    setDirty(false);
    const next = new URLSearchParams(params);
    next.set("file", path);
    setParams(next, { replace: true });
    if (line !== null) setGoTo({ line, nonce: Date.now() });
  };
  const select = (path: string, line: number | null = null): void => {
    if (path === selected) {
      setCenter("code");
      if (line !== null) setGoTo({ line, nonce: Date.now() });
      return;
    }
    if (dirty) {
      setPendingSelect({ path, line });
      return;
    }
    open(path, line);
  };

  const blocked = checks.data?.check_report.blocked ?? false;
  const sideTabs: { id: SideTab; label: string; content: ReactNode; count?: number }[] = [
    { id: "assistant", label: t("studio.tabs.assistant"), content: <ChatPanel appId={draft.app_id} draftId={draft.id} openPath={selected} dirty={unsaved} log={chat} onLog={setChat} /> },
    {
      id: "checks",
      label: t("studio.tabs.checks"),
      ...(checks.data === undefined ? {} : { count: checks.data.check_report.findings.length }),
      content: checks.isPending ? (
        <LoadingBlock lines={3} />
      ) : checks.isError ? (
        <ErrorState error={checks.error} onRetry={() => void checks.refetch()} />
      ) : (
        <ChecksPanel preview={checks.data} onOpenLocation={select} />
      ),
    },
    {
      id: "changes",
      label: t("studio.tabs.changes"),
      ...(checks.data === undefined ? {} : { count: checks.data.capability_diff.length }),
      content: checks.isPending ? (
        <LoadingBlock lines={3} />
      ) : checks.isError ? (
        <ErrorState error={checks.error} onRetry={() => void checks.refetch()} />
      ) : (
        <ChangesPanel preview={checks.data} />
      ),
    },
    {
      id: "preview",
      label: t("studio.tabs.preview"),
      content: (
        <div className="stack-sm">
          <p className="meta">{t("builder.previewNote")}</p>
          <Button
            icon="play"
            busy={startPreview.isPending}
            disabled={unsaved}
            onClick={() => {
              startPreview.mutate([draft.app_id, draft.id]);
            }}
          >
            {preview === undefined ? t("builder.preview") : t("studio.reloadPreview")}
          </Button>
          {unsaved ? <p className="meta">{t("studio.saveFirst")}</p> : null}
          {startPreview.isError ? <ErrorState error={startPreview.error} triggered /> : null}
          {preview === undefined ? null : <PreviewPanel draft={draft} preview={preview} />}
        </div>
      ),
    },
  ];

  return (
    <>
      <PageHeader
        title={t("builder.title", { app: draft.app_name })}
        intro={t("builder.intro")}
        breadcrumbs={[
          { label: t("myApps.title"), to: "/apps" },
          { label: draft.app_name, to: `/apps/${encodeURIComponent(draft.app_id)}` },
          { label: t("nav.builder") },
        ]}
        meta={
          <span className="meta">
            {t("studio.headLine", { commit: draft.head_commit_id.slice(0, 8), when: relativeTime(draft.updated_at) })}
          </span>
        }
        actions={
          <>
            {isBlockApp ? (
              <Button
                icon="blocks"
                disabled={unsaved}
                onClick={() => {
                  void navigate(`/build/${encodeURIComponent(draft.app_id)}`);
                }}
              >
                {t("simple.simpleToggle")}
              </Button>
            ) : null}
            <Button
              icon="book-open"
              onClick={() => {
                setRulesOpen(true);
              }}
            >
              {t("builder.rules.title")}
            </Button>
            <Button
              icon="upload"
              disabled={unsaved}
              onClick={() => {
                setUploadOpen(true);
              }}
            >
              {t("upload.titleDraft")}
            </Button>
            <Button
              icon="play"
              busy={startPreview.isPending}
              disabled={unsaved}
              onClick={() => {
                startPreview.mutate([draft.app_id, draft.id]);
              }}
            >
              {t("builder.preview")}
            </Button>
            <Button
              variant="primary"
              icon="send"
              disabled={unsaved}
              data-tour="builder-submit"
              onClick={() => {
                setPublishOpen(true);
              }}
            >
              {t("builder.requestPublish")}
            </Button>
          </>
        }
      />
      {unsaved ? (
        <Alert tone="warning" live="polite">
          <p>{t("builder.unsaved")}</p>
        </Alert>
      ) : null}
      {blocked ? (
        <Alert
          tone="danger"
          actions={
            <Button
              size="sm"
              onClick={() => {
                setSide("checks");
              }}
            >
              {t("studio.showChecks")}
            </Button>
          }
        >
          <p>{t("studio.blockedBanner")}</p>
        </Alert>
      ) : null}
      {/* The settings form does not need the file tree; it gets its width. */}
      <div className={center === "settings" ? "builder builder--settings" : "builder"} data-tour="builder-workspace">
        {center === "code" ? (
          <FileTree
            files={draft.files}
            selected={selected}
            findings={checks.data?.check_report.findings ?? []}
            onSelect={(path) => {
              select(path);
            }}
            onNewFile={() => {
              setNewFileOpen(true);
            }}
          />
        ) : null}
        <section className="builder__pane builder__center" aria-label={t("studio.editor")}>
          <Tabs
            label={t("studio.editor")}
            variant="segmented"
            selected={center}
            onSelect={(id) => {
              setCenter(id as "settings" | "code");
            }}
            items={[
              {
                id: "settings",
                label: t("manifestForm.tabs.settings"),
                content:
                  hasManifest && manifestFile.isPending ? (
                    <LoadingBlock lines={8} label={t("common.loading")} />
                  ) : hasManifest && manifestFile.isError ? (
                    <ErrorState error={manifestFile.error} onRetry={() => void manifestFile.refetch()} />
                  ) : (
                    <ManifestSettings
                      appId={draft.app_id}
                      text={manifestText ?? manifestFile.data?.content ?? undefined}
                      saved={manifestFile.data?.content ?? undefined}
                      onChange={(text) => {
                        setManifestText(text === manifestFile.data?.content ? undefined : text);
                      }}
                      onSave={(note) => {
                        if (manifestText === undefined) return;
                        saveManifest.mutate([draft.app_id, draft.id, MANIFEST_PATH, { content: manifestText, base_commit_id: draft.head_commit_id, note }]);
                      }}
                      onDiscard={() => {
                        setManifestText(undefined);
                      }}
                      saving={saveManifest.isPending}
                      saveError={saveManifest.isError ? saveManifest.error : undefined}
                      files={draft.files.map((f) => f.path)}
                      preview={checks.data}
                      onEditAsFile={(line) => {
                        select(MANIFEST_PATH, line);
                        setCenter("code");
                      }}
                    />
                  ),
              },
              {
                id: "code",
                label: t("manifestForm.tabs.code"),
                content:
                  selected !== undefined && file.isSuccess ? (
                    <EditorPane
                      key={`${file.data.path}@${file.data.head_commit_id}`}
                      draft={draft}
                      file={file.data}
                      goTo={goTo}
                      onDirtyChange={setDirty}
                      {...(file.data.path === MANIFEST_PATH ? { buffer: { value: manifestText, onChange: setManifestText } } : {})}
                    />
                  ) : (
                    <div className="builder__editor">
                      {selected === undefined ? <p className="meta">{t("builder.noFile")}</p> : null}
                      {selected !== undefined && file.isPending ? <LoadingBlock lines={8} label={t("common.loading")} /> : null}
                      {file.isError ? <ErrorState error={file.error} onRetry={() => void file.refetch()} /> : null}
                    </div>
                  ),
              },
            ]}
          />
        </section>
        <section className="builder__pane builder__side" aria-label={t("studio.sidePanel")} data-tour="builder-side">
          <Tabs
            label={t("studio.sidePanel")}
            variant="segmented"
            selected={side}
            onSelect={(id) => {
              setSide(id as SideTab);
            }}
            items={sideTabs}
          />
        </section>
      </div>
      <BuildRulesDrawer
        open={rulesOpen}
        onClose={() => {
          setRulesOpen(false);
        }}
      />
      <UploadDialog
        open={uploadOpen}
        target={{ kind: "draft", appId: draft.app_id, draftId: draft.id }}
        onClose={() => {
          setUploadOpen(false);
        }}
      />
      <PublishDialog
        open={publishOpen}
        appId={draft.app_id}
        draftId={draft.id}
        headCommitId={draft.head_commit_id}
        onClose={() => {
          setPublishOpen(false);
        }}
        onOpenFile={(path, line) => {
          setPublishOpen(false);
          select(path, line);
        }}
        onOpenSettings={() => {
          setPublishOpen(false);
          setCenter("settings");
        }}
      />
      <NewFileDialog
        draft={draft}
        open={newFileOpen}
        onClose={() => {
          setNewFileOpen(false);
        }}
        onCreated={(path) => {
          open(path, null);
        }}
      />
      <ConfirmDialog
        open={pendingSelect !== undefined}
        title={t("studio.discardTitle")}
        description={t("builder.discardConfirm")}
        confirmLabel={t("studio.discard")}
        onCancel={() => {
          setPendingSelect(undefined);
        }}
        onConfirm={() => {
          if (pendingSelect !== undefined) open(pendingSelect.path, pendingSelect.line);
          setPendingSelect(undefined);
        }}
      />
    </>
  );
}

export function BuilderPage(): ReactNode {
  // `/build/{draft_id}` (target `studio:draft`): a draft is named by its app's id.
  const { draftId: appId = "" } = useParams();
  const { t } = useI18n();
  const [params] = useSearchParams();
  const query = useRead("draft", [appId]);
  if (query.isPending) {
    return (
      <>
        <PageHeader title={t("studio.loadingTitle")} />
        <LoadingBlock lines={8} label={t("common.loading")} />
      </>
    );
  }
  if (query.isError) {
    return (
      <>
        <PageHeader title={t("studio.unavailableTitle")} breadcrumbs={[{ label: t("myApps.title"), to: "/apps" }]} />
        <ErrorState error={query.error} onRetry={() => void query.refetch()} />
      </>
    );
  }
  // Block apps open in the simple workspace; `?mode=code` shows the files of the same draft.
  if (params.get("mode") !== "code" && query.data.files.some((f) => f.path === SCREENS_PATH)) {
    return (
      <Suspense fallback={<LoadingBlock lines={8} label={t("common.loading")} />}>
        <SimpleWorkspace key={query.data.id} draft={query.data} />
      </Suspense>
    );
  }
  return <BuilderWorkspace draft={query.data} />;
}
