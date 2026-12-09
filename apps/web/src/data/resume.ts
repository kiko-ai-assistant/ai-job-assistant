import { demoStorage, type DemoStorage } from "./demo-storage.ts";

export type Resume = Readonly<{ name: string }>;

type ResumeSelection =
  | { status: "saved"; resume: Resume }
  | { status: "rejected"; reason: "format" | "empty" };

const resumeKey = "kiko.demo.resume";

export function loadResume(storage: DemoStorage = demoStorage): Resume | null {
  const name = storage.getItem(resumeKey);
  return name ? { name } : null;
}

export function selectResume(
  file: Pick<File, "name" | "size">,
  storage: DemoStorage = demoStorage,
): ResumeSelection {
  if (!/\.(pdf|docx)$/i.test(file.name)) {
    return { status: "rejected", reason: "format" };
  }

  if (file.size === 0) {
    return { status: "rejected", reason: "empty" };
  }

  storage.setItem(resumeKey, file.name);
  return { status: "saved", resume: { name: file.name } };
}
