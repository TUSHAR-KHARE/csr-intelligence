// Presentation only: decimal-string rounding, never analytical calculations.
// Round half to even at two decimal places, trim fractional zeros, group thousands.
export function formatNumber(value) {
  if (value === null || value === undefined) return 'N/A';
  const text = String(value);
  const match = /^([+-]?)(\d+)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(text);
  if (!match) return 'N/A';
  const exponent = Number(match[4] ?? 0);
  if (!Number.isSafeInteger(exponent) || Math.abs(exponent) > 10000) return 'Outside display range';
  const digits = match[2] + (match[3] ?? '');
  const position = match[2].length + exponent + 2;
  let cents;
  if (position >= digits.length) {
    cents = BigInt(digits + '0'.repeat(position - digits.length));
  } else {
    cents = BigInt(position > 0 ? digits.slice(0, position) : '0');
    const discarded = position >= 0 ? digits.slice(position) : '0';
    const first = Number(discarded[0] ?? 0);
    const more = /[1-9]/.test(discarded.slice(1));
    if (first > 5 || (first === 5 && (more || cents % 2n === 1n))) cents += 1n;
  }
  const whole = (cents / 100n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  const fraction = (cents % 100n).toString().padStart(2, '0').replace(/0+$/, '');
  return `${match[1] === '-' && cents !== 0n ? '-' : ''}${whole}${fraction ? `.${fraction}` : ''}`;
}
