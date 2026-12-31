<template>
  <DarkModeToggle />
  <ErrorPage
    v-if="unauthorized"
    :code="401"
    title="Unauthorized"
    message="Oops! You do not have permission to access this resource."
  />
  <div v-else class="container-fluid">
    <TrendsChart ref="trendsChart" />
    <PortfolioTable ref="portfolioTable" @portfolio-loaded="onPortfolioLoaded" />
  </div>
  <WatchlistModal v-if="!unauthorized" @watchlist-saved="onWatchlistSaved" />
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue';
import DarkModeToggle from './components/DarkModeToggle.vue';
import TrendsChart from './components/TrendsChart.vue';
import PortfolioTable from './components/PortfolioTable.vue';
import WatchlistModal from './components/WatchlistModal.vue';
import ErrorPage from './components/ErrorPage.vue';
import { unauthorized } from './js/api';

/** Root application component — composes all page-level Vue components. */

const trendsChart = ref<InstanceType<typeof TrendsChart> | null>(null);
const portfolioTable = ref<InstanceType<typeof PortfolioTable> | null>(null);

function onPortfolioLoaded(snapshotId: string | null): void {
    void trendsChart.value?.fetchMarketState(snapshotId);
}

function onWatchlistSaved(): void {
    void portfolioTable.value?.fetchPortfolio();
}

const REFRESH_AFTER_HIDDEN_MS = 5 * 60 * 1000;
let hiddenAt: number | null = null;

/** Reloads data when the installed app returns to the foreground after being hidden for a while. */
function onVisibilityChange(): void {
    if (document.visibilityState === 'hidden') {
        hiddenAt = Date.now();
        return;
    }
    const wasHiddenLongEnough = hiddenAt !== null && Date.now() - hiddenAt >= REFRESH_AFTER_HIDDEN_MS;
    hiddenAt = null;
    const isInstalledApp = window.matchMedia('(display-mode: standalone)').matches;
    if (isInstalledApp && wasHiddenLongEnough && !unauthorized.value) {
        void portfolioTable.value?.fetchPortfolio();
    }
}

onMounted(() => document.addEventListener('visibilitychange', onVisibilityChange));
onUnmounted(() => document.removeEventListener('visibilitychange', onVisibilityChange));
</script>
