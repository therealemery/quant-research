// Each mark is already the cumulative difference from holding, in fen.
const curveRenderers = new WeakMap();
const curveObserver = new ResizeObserver(entries => {
  for (const {target} of entries) {
    if (!target.isConnected) curveObserver.unobserve(target);
    else curveRenderers.get(target)?.();
  }
});
let curveSequence = 0;

function drawCurve(element, points) {
  curveObserver.unobserve(element);
  curveRenderers.delete(element);
  element.replaceChildren();
  if (!points.length) {
    element.textContent = '暂无可核验的日结记录';
    return;
  }
  const values = points.map(p => p.increment / 100);
  const top = Math.max(0, ...values);
  const bottom = Math.min(0, ...values);
  const raw = (top - bottom || 4) / 4;
  const order = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find(n => n * order >= raw) * order;
  const low = Math.floor(bottom / step);
  const high = Math.ceil(top / step) || (bottom ? 0 : 4);
  const number = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 4});
  const money = new Intl.NumberFormat('zh-CN', {style: 'currency', currency: 'CNY'});
  const id = 'area-' + ++curveSequence;
  const last = values.length - 1;

  function render() {
    const w = element.clientWidth, h = element.clientHeight;
    if (!w || !h) return;
    const l = Math.max(44, 11 + 7 * Math.max(...[low,high].map(i => number.format(i * step).length)));
    const r = w - 19;
    const x = i => last ? l + (r - l) * i / last : (r + l) / 2;
    const y = v => 12 + (h - 43) * (high - v / step) / (high - low);
    const line = values.map((v,i) => x(i) + ',' + y(v)).join(' L');
    let grid = '';
    for (let i = low; i <= high; i++) {
      const at = y(i * step);
      grid += `<path d="M${l} ${at}H${r}" stroke="${i ? '#dfe8ea' : '#b7c8cc'}" stroke-dasharray="${i ? '3 4' : 'none'}"/>
        <text x="${l-10}" y="${at+4}" text-anchor="end">${number.format(i * step)}</text>`;
    }
    const ticks = Math.min(last, Math.max(1, Math.floor((r-l) / 78)));
    for (let j = 0; j <= ticks; j++) {
      const i = Math.round(last * j / (ticks || 1));
      const date = String(points[i].day).slice(5,10).replace(/[^0-9-]/g,'').replace('-','/');
      grid += `<text x="${x(i)}" y="${h-6}" text-anchor="middle">${date}</text>`;
    }
    element.innerHTML = `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="相对持有的累计增量，期末 ${money.format(values[last])}" fill="#748596" font-size="11">
      <defs><linearGradient id="${id}" x2="0" y2="1">
        <stop stop-color="#11b491" stop-opacity=".25"/>
        <stop offset="1" stop-color="#11b491" stop-opacity=".015"/>
      </linearGradient></defs>
      ${grid}
      <path d="M${line} V${y(0)} H${x(0)}Z" fill="url(#${id})"/>
      <path d="M${line}" stroke="#008f76" fill="none" stroke-width="2.4" stroke-linejoin="round"/>
      <path class="cross" stroke="#739092" stroke-dasharray="3 3"/>
      <circle r="5" fill="#008f76" stroke="white" stroke-width="2" cx="${x(last)}" cy="${y(values[last])}"/>
    </svg><div class="tip" hidden></div>`;
    const svg = element.querySelector('svg');
    const cross = element.querySelector('.cross');
    const dot = element.querySelector('circle');
    const tip = element.querySelector('.tip');
    svg.onpointermove = event => {
      const offset = event.clientX - svg.getBoundingClientRect().left;
      const i = Math.max(0, Math.min(last, Math.round((offset-l) * last / (r-l))));
      cross.setAttribute('d', `M${x(i)} 12V${h-31}`);
      dot.setAttribute('cx', x(i));
      dot.setAttribute('cy', y(values[i]));
      tip.textContent = points[i].day + '  ·  ' + money.format(values[i]);
      tip.hidden = false;
      tip.style.left = Math.max(0, Math.min(w-tip.offsetWidth, x(i)-tip.offsetWidth/2)) + 'px';
      tip.style.top = (y(values[i]) < 48 ? y(values[i])+12 : y(values[i])-45) + 'px';
    };
    svg.onpointerleave = () => {
      tip.hidden = true;
      cross.removeAttribute('d');
      dot.setAttribute('cx', x(last));
      dot.setAttribute('cy', y(values[last]));
    };
  }
  curveRenderers.set(element, render);
  curveObserver.observe(element);
  render();
}
