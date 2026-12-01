const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function element(seat) {
  return {
    dataset: {seat}, disabled: false, textContent: '', hidden: true, attributes: {},
    handlers: new Map(),
    setAttribute(key, value) { this.attributes[key] = value; },
    addEventListener(name, handler) { this.handlers.set(name, handler); },
    classList: {toggle() {}},
  };
}

const seats = ['A1', 'A2'].map(element);
const fields = Object.fromEntries([
  '#selected-count', '#selected-label', '#total-amount', '#confirm-booking',
  '#quantity-value', '#quantity-minus', '#quantity-plus', '#remaining', '#selection-error',
  '#countdown', '#start-booking', '#sale-reset', '#date-select',
].map(key => [key, element()]));
const notices = [];
const intervals = new Map();
const drafts = new Map([['tg-selection-test', JSON.stringify({seats: ['A1', 'A2'], quantity: 4})]]);
const window = {};
const context = vm.createContext({
  window, AbortController,
  document: {querySelectorAll: () => seats},
  setTimeout, clearTimeout, setInterval: (handler, ms) => intervals.set(ms, handler),
  fetch: async () => ({ok: false}),
});
for (const name of ['request', 'selection', 'detail']) {
  vm.runInContext(fs.readFileSync(`static/booking/${name}.js`, 'utf8'), context);
}
const shared = {
  $: key => fields[key],
  storage: {
    getItem: key => drafts.get(key) ?? null,
    setItem: (key, value) => drafts.set(key, value),
  },
  fieldError: (...args) => notices.push(args),
  event: () => {},
  isBlocked: () => false,
  isOffline: () => false,
};

(async () => {
  const makeSelection = reserved => window.ticketGuardPages.mountSelection({
    ...shared, price: 55000, attemptId: 'test', reserved, initialSequence: 0,
  });
  const selection = makeSelection(true);
  selection.updateInventory({sold: ['A1'], remaining: 28});
  assert.equal(seats[0].disabled, true);
  assert.equal(selection.selectedSeats().join(','), 'A2');
  assert.equal(fields['#total-amount'].textContent, '55,000원');
  assert.equal(notices.length, 1);
  selection.updateInventory({sold: ['A1', 'A2'], remaining: 28});
  assert.equal(fields['#confirm-booking'].disabled, true);
  selection.updateInventory({sold: [], remaining: 28});
  assert.equal(seats[0].disabled, false);
  assert.equal(seats[0].attributes['aria-label'], 'A열 1번 선택 가능');

  drafts.set('tg-selection-test', JSON.stringify({seats: [], quantity: 4}));
  const generalSelection = makeSelection(false);
  generalSelection.updateInventory({remaining: 2});
  assert.equal(fields['#remaining'].textContent, 2);
  assert.equal(fields['#confirm-booking'].disabled, true);
  fields['#quantity-minus'].handlers.get('click')();
  fields['#quantity-minus'].handlers.get('click')();
  assert.equal(fields['#confirm-booking'].disabled, false);

  const startButton = fields['#start-booking'];
  fields['#countdown'].dataset = {opensAt: Date.now() + 60000, resetsAt: Date.now() + 3660000};
  const bookingError = {code: 'UNAVAILABLE'};
  let reportedError;
  window.ticketGuardPages.mountDetail({
    ...shared, showId: 'test', getPageId: () => 'page', isMoving: () => false,
    requestTimeoutMs: window.ticketGuardPages.requestTimeoutMs,
    api: async () => { throw bookingError; },
    failure: error => { reportedError = error; },
  });
  assert.equal(startButton.disabled, true);
  fields['#countdown'].dataset.opensAt = Date.now() - 1000;
  intervals.get(1000)();
  assert.equal(startButton.disabled, false);
  assert.match(fields['#sale-reset'].textContent, /좌석 초기화까지/);
  // Real browsers clear currentTarget before the asynchronous request finishes.
  const click = {currentTarget: startButton};
  const result = startButton.handlers.get('click')(click);
  click.currentTarget = null;
  await result;
  assert.equal(reportedError, bookingError);
  assert.equal(startButton.disabled, false);
  console.log('Seat updates, lost selections, countdown and booking rejection recovery passed.');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
