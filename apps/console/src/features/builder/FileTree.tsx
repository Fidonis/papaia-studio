/**
 * File tree of a draft: folders (collapsible), files with a marker when the
 * check pipeline reports findings for them, and "new file".
 *
 * A native `<details>` per folder keeps the tree keyboard and screen reader
 * friendly without a custom tree widget; files are buttons with
 * `aria-current` for the open file.
 */
import type { ReactNode } from "react";

import type { CheckFinding, DraftFile } from "../../api/types";
import { Button } from "../../components/Button";
import { Icon } from "../../components/Icon";
import { useI18n } from "../../i18n";

interface Folder {
  readonly name: string;
  readonly path: string;
  readonly folders: Folder[];
  readonly files: DraftFile[];
}

/** Builds a folder tree from flat paths (sorted: folders first, then files). */
export function buildTree(files: readonly DraftFile[]): Folder {
  const root: Folder = { name: "", path: "", folders: [], files: [] };
  for (const file of [...files].sort((a, b) => a.path.localeCompare(b.path))) {
    const parts = file.path.split("/");
    let node = root;
    for (const part of parts.slice(0, -1)) {
      let next = node.folders.find((f) => f.name === part);
      if (next === undefined) {
        next = { name: part, path: node.path === "" ? part : `${node.path}/${part}`, folders: [], files: [] };
        node.folders.push(next);
      }
      node = next;
    }
    node.files.push(file);
  }
  return root;
}

/**
 * Whether `path` is acceptable for a new file: relative, no `..`, no empty
 * or hidden segments, a conservative character set, and not taken yet. The
 * server validates paths again (check `bundle.invalid_path`).
 */
export function isValidNewPath(path: string, existing: readonly string[]): boolean {
  if (path.length === 0 || path.length > 256 || existing.includes(path)) return false;
  if (!/^[A-Za-z0-9][A-Za-z0-9._/-]*$/u.test(path)) return false;
  return path.split("/").every((segment) => segment !== "" && segment !== "." && segment !== ".." && !segment.startsWith("."));
}

function FolderNode({ folder, selected, flagged, onSelect, depth }: {
  readonly folder: Folder;
  readonly selected: string | undefined;
  readonly flagged: ReadonlyMap<string, "block" | "warn">;
  readonly onSelect: (path: string) => void;
  readonly depth: number;
}): ReactNode {
  const { t } = useI18n();
  return (
    <ul className="file-tree">
      {folder.folders.map((sub) => (
        <li key={sub.path}>
          <details open={depth < 1 || (selected?.startsWith(`${sub.path}/`) ?? false)}>
            <summary className="file-tree__folder">
              <Icon name="folder" />
              <span>{sub.name}</span>
            </summary>
            <FolderNode folder={sub} selected={selected} flagged={flagged} onSelect={onSelect} depth={depth + 1} />
          </details>
        </li>
      ))}
      {folder.files.map((file) => {
        const flag = flagged.get(file.path);
        const name = file.path.split("/").pop() ?? file.path;
        return (
          <li key={file.path}>
            <button
              type="button"
              aria-current={file.path === selected ? "true" : undefined}
              onClick={() => {
                onSelect(file.path);
              }}
              title={file.path}
            >
              <Icon name={file.path === "papaia-studio.yaml" ? "shield" : "file-text"} />
              <span className="file-tree__name">{name}</span>
              {flag === undefined ? null : (
                <span className={`file-tree__flag file-tree__flag--${flag}`}>
                  <Icon name={flag === "block" ? "circle-x" : "triangle-alert"} size={14} label={flag === "block" ? t("studio.fileBlocked") : t("studio.fileWarn")} />
                </span>
              )}
            </button>
          </li>
        );
      })}
    </ul>
  );
}

export function FileTree({ files, selected, findings, onSelect, onNewFile }: {
  readonly files: readonly DraftFile[];
  readonly selected: string | undefined;
  readonly findings: readonly CheckFinding[];
  readonly onSelect: (path: string) => void;
  readonly onNewFile: () => void;
}): ReactNode {
  const { t } = useI18n();
  const flagged = new Map<string, "block" | "warn">();
  for (const f of findings) {
    if (f.file === null || f.severity === "info") continue;
    if (flagged.get(f.file) !== "block") flagged.set(f.file, f.severity);
  }
  return (
    <nav className="builder__pane builder__files" aria-label={t("builder.files")}>
      <div className="builder__pane-head">
        <h2>{t("builder.files")}</h2>
        <Button size="sm" variant="ghost" icon="plus" onClick={onNewFile}>
          {t("studio.newFile")}
        </Button>
      </div>
      <FolderNode folder={buildTree(files)} selected={selected} flagged={flagged} onSelect={onSelect} depth={0} />
    </nav>
  );
}
