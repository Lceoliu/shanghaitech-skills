// Observe only the next chat response. The site keeps its original request and response.
() => {
  const original = window.fetch;
  const pieces = [];
  let wake;
  const push = value => {
    pieces.push(value);
    if (wake) wake();
  };
  // Drain the clone as it arrives: the UI may abort fetch immediately after [DONE].
  const drain = async response => {
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) return push(null);
        push(value);
      }
    } catch (err) {
      push(err);
    }
  };
  window.fetch = async function (...args) {
    const response = await original.apply(this, args);
    const url = new URL(response.url);
    if (url.origin === location.origin && url.pathname === "/htk/chat/start/chat") {
      window.fetch = original;
      if (response.ok && response.headers.get("content-type")?.includes("text/event-stream"))
        drain(response.clone());
      else push(Error("GenAI did not return a chat stream"));
    }
    return response;
  };
  window.skdReadAnswer = async () => {
    if (pieces.length === 0) {
      await new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(Error("GenAI stream idle")), 180000);
        wake = () => { clearTimeout(timer); wake = null; resolve(); };
      });
    }
    const piece = pieces.shift();
    if (piece instanceof Error) throw piece;
    return piece;
  };
}
