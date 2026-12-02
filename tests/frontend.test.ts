import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import test from 'node:test';
import * as cheerio from 'cheerio';

class TestLogic {
  props: Record<string, unknown>;
  state: Record<string, unknown> = {};
  constructor(props: Record<string, unknown> = {}) { this.props = props; }
  setState(update: Record<string, unknown>) { this.state = { ...this.state, ...update }; }
}

test('committed frontend compiles and exposes connected API interactions', () => {
  const html = readFileSync(resolve('Rodeo Landing.dc.html'), 'utf8');
  const $ = cheerio.load(html);
  const source = $('script[data-dc-script]').text();
  assert.match(source, /fetch\('\/v1\/quote-requests'/);
  assert.match(source, /fetch\('\/v1\/handoffs'/);
  assert.match(source, /\/v1\/forecast/);
  assert.match(source, /\/v1\/recommendation/);
  assert.match(source, /navigator\.geolocation\.watchPosition/);
  assert.match(source, /\/v1\/routes\/live/);
  assert.ok($('#rodeo-live-map').length === 1);

  const factory = new Function('DCLogic', 'StreamableLogic', 'React', `${source}; return Component;`) as
    (logic: typeof TestLogic, streamable: typeof TestLogic, react: Record<string, unknown>) => new (props?: Record<string, unknown>) => TestLogic & { renderVals(): Record<string, unknown> };
  const Component = factory(TestLogic, TestLogic, {});
  const component = new Component({ accentColor: '#2b3a78' });
  const values = component.renderVals();
  assert.equal((values.locations as unknown[]).length, 7);
  assert.equal(values.dest, 'Columbia University');
  assert.equal(values.scheduledTime, '16:30');
  assert.match(String(values.whenLabel), /4:30 PM/);
  assert.equal((values.rows as unknown[]).length, 3);
  assert.equal(values.buttonLabel, 'Lasso the best price');
});
