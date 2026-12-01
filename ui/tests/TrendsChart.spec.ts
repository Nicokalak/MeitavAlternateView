import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils';
import App from '../src/App.vue';
import PortfolioTable from '../src/components/PortfolioTable.vue';
import TrendsChart from '../src/components/TrendsChart.vue';
import { unauthorized } from '../src/js/api';

const mockMarketState = {
  marketState: 'REGULAR',
  trend: 100,
  yahoo_trend: 100,
  watchlist_trend: 1.5,
  'top-gainer': { symbol: 'AAPL' },
  'top-gainer%': { symbol: 'AAPL' },
  'top-loser': { symbol: 'MSFT' },
  'top-loser%': { symbol: 'MSFT' },
  'top-mover': { symbol: 'AAPL' },
  trending: { symbol: 'AAPL' },
  'up-down': { up: 1, down: 1 },
};

const mockTrends = {
  PRE_histo: {},
  REGULAR_histo: { '20261125T17:07:41': -3200.87 },
  POST_histo: {},
};

describe('TrendsChart fetch ordering', () => {
  let wrapper: VueWrapper | null = null;

  beforeEach(() => {
    unauthorized.value = false;
  });

  afterEach(() => {
    wrapper?.unmount();
    wrapper = null;
  });

  it('does not fetch marketState or trends on TrendsChart mount alone', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);

    wrapper = mount(TrendsChart);
    await flushPromises();

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('fetches marketState and trends only after portfolio finishes loading', async () => {
    let resolvePortfolio!: (value: Response) => void;
    const portfolioPromise = new Promise<Response>((resolve) => {
      resolvePortfolio = resolve;
    });

    const callOrder: string[] = [];
    const fetchMock = vi.fn((url: string) => {
      callOrder.push(url);
      if (url === 'portfolio') {
        return portfolioPromise;
      }
      if (url === 'marketState') {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => mockMarketState,
        } as Response);
      }
      if (url === 'trends') {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => mockTrends,
        } as Response);
      }
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => [],
      } as Response);
    });
    vi.stubGlobal('fetch', fetchMock);

    wrapper = mount(App);
    await flushPromises();

    // Before portfolio resolves, marketState and trends must NOT have been called
    expect(callOrder).toContain('portfolio');
    expect(callOrder).not.toContain('marketState');
    expect(callOrder).not.toContain('trends');

    // Now resolve portfolio
    resolvePortfolio({
      ok: true,
      status: 200,
      json: async () => [],
    } as Response);
    await flushPromises();

    // marketState and trends must be called after portfolio, in order
    expect(callOrder.filter((u) => u === 'marketState')).toHaveLength(1);
    expect(callOrder.filter((u) => u === 'trends')).toHaveLength(1);
    expect(callOrder.indexOf('portfolio')).toBeLessThan(callOrder.indexOf('marketState'));
    expect(callOrder.indexOf('marketState')).toBeLessThan(callOrder.indexOf('trends'));
  });

  it('requests marketState for the same snapshot the portfolio table was loaded from', async () => {
    const callOrder: string[] = [];
    const fetchMock = vi.fn((url: string) => {
      callOrder.push(url);
      if (url === 'portfolio') {
        return Promise.resolve({
          ok: true,
          status: 200,
          headers: new Headers({ 'X-Portfolio-Snapshot': '42' }),
          json: async () => [],
        } as Response);
      }
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => (url === 'trends' ? mockTrends : url === 'watchList' ? [] : mockMarketState),
      } as Response);
    });
    vi.stubGlobal('fetch', fetchMock);

    wrapper = mount(App);
    await flushPromises();

    expect(callOrder.filter((u) => u !== 'watchList')).toEqual([
      'portfolio',
      'marketState?snapshot=42',
      'trends',
    ]);
  });

  it('ignores stale out-of-order portfolio responses and aborts superseded requests', async () => {
    const signals: AbortSignal[] = [];
    const resolvers: Array<(value: Response) => void> = [];

    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url === 'portfolio') {
        if (init?.signal) signals.push(init.signal);
        return new Promise<Response>((resolve) => {
          resolvers.push(resolve);
        });
      }
      if (url === 'marketState') {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => mockMarketState,
        } as Response);
      }
      if (url === 'trends') {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => mockTrends,
        } as Response);
      }
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => [],
      } as Response);
    });
    vi.stubGlobal('fetch', fetchMock);

    wrapper = mount(App);
    await flushPromises();

    // Trigger a second portfolio refresh (e.g. auto-refresh or watchlist save) before the first resolves
    const tableVm = wrapper.findComponent(PortfolioTable).vm as unknown as {
      fetchPortfolio: () => Promise<void>;
    };
    const secondFetch = tableVm.fetchPortfolio();
    await flushPromises();

    expect(resolvers).toHaveLength(2);
    expect(signals[0]?.aborted).toBe(true);
    expect(signals[1]?.aborted).toBe(false);

    // Resolve the newer request first
    resolvers[1]({
      ok: true,
      status: 200,
      json: async () => [],
    } as Response);
    await flushPromises();

    // Resolve the stale first request afterwards (e.g. if fetch didn't reject on abort)
    resolvers[0]({
      ok: true,
      status: 200,
      json: async () => [],
    } as Response);
    await flushPromises();

    await Promise.all([secondFetch]);
    await flushPromises();

    // marketState should only have been triggered once (by the newer portfolio load)
    const marketStateCalls = fetchMock.mock.calls.filter(([u]) => u === 'marketState');
    expect(marketStateCalls).toHaveLength(1);
  });

  it('ignores stale out-of-order marketState responses', async () => {
    const marketResolvers: Array<(value: Response) => void> = [];
    const signals: AbortSignal[] = [];

    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url === 'marketState') {
        if (init?.signal) signals.push(init.signal);
        return new Promise<Response>((resolve) => {
          marketResolvers.push(resolve);
        });
      }
      if (url === 'trends') {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => mockTrends,
        } as Response);
      }
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => [],
      } as Response);
    });
    vi.stubGlobal('fetch', fetchMock);

    wrapper = mount(TrendsChart);
    const vm = wrapper.vm as unknown as { fetchMarketState: () => Promise<void> };

    const p1 = vm.fetchMarketState();
    const p2 = vm.fetchMarketState();

    expect(marketResolvers).toHaveLength(2);
    expect(signals[0]?.aborted).toBe(true);
    expect(signals[1]?.aborted).toBe(false);

    // Resolve newer request with REGULAR, then stale request with PRE
    marketResolvers[1]({
      ok: true,
      status: 200,
      json: async () => ({ ...mockMarketState, marketState: 'REGULAR' }),
    } as Response);
    marketResolvers[0]({
      ok: true,
      status: 200,
      json: async () => ({ ...mockMarketState, marketState: 'PRE' }),
    } as Response);

    await Promise.all([p1, p2]);
    await flushPromises();

    expect(wrapper.find('#market_status').text()).toContain('Regular market');
  });
});
