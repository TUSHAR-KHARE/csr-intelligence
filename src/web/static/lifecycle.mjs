// The lifecycle policy is independent of dashboard rendering.
export function bindLifecycle(session, input, target = window) {
  input.value = '';
  const reset = () => { input.value = ''; session.reset(); };
  target.addEventListener('pagehide', () => { input.value = ''; session.dispose(); });
  target.addEventListener('pageshow', event => { if (event.persisted) reset(); });
  return reset;
}
