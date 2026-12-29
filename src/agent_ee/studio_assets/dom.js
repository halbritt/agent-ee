export const $ = (id) => document.getElementById(id);

// API, project and local file strings stay text at every insertion point.
export function element(tag, text, className) {
  const e = document.createElement(tag);
  e.textContent = text;
  if (className) e.className = className;
  return e;
}

export function save(blob, filename) {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

export function localURL(file) {
  if (!file?.url) return null;
  try {
    const url = new URL(file.url, location.href);
    if (url.origin === location.origin && url.protocol === location.protocol) return url.href;
  } catch {
    // A partial build can have an unavailable artifact.
  }
  return null;
}
