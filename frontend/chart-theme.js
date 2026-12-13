/** Shared chart palette and options for every statistical page. */
(function (global) {
  'use strict';

  function cssColor(name, fallback) {
    if (!global.document) return fallback;
    return getComputedStyle(global.document.documentElement).getPropertyValue(name).trim() || fallback;
  }

  function withAlpha(color, alpha) {
    const match = /^#([\da-f]{6})$/i.exec(color || '');
    if (!match) return color;
    const value = match[1];
    const r = parseInt(value.slice(0, 2), 16);
    const g = parseInt(value.slice(2, 4), 16);
    const b = parseInt(value.slice(4, 6), 16);
    return 'rgba(' + r + ', ' + g + ', ' + b + ', ' + alpha + ')';
  }

  const colors = {
    get paper() { return cssColor('--cs-paper', '#f2eee8'); },
    get cream() { return this.paper; },
    get muted() { return cssColor('--cs-muted', '#a8a9ab'); },
    get legend() { return this.muted; },
    get tick() { return this.muted; },
    get grid() { return cssColor('--cs-line', 'rgba(242, 238, 232, .13)'); },
    get surface() { return cssColor('--cs-surface', '#171a20'); },
    get accent() { return cssColor('--cs-accent', '#e6544b'); },
    get accentStrong() { return cssColor('--cs-accent-strong', '#f06b5e'); },
    get accentButton() { return cssColor('--cs-accent-button', '#c13a34'); },
    get negative() { return cssColor('--cs-negative', '#ee776d'); },
    get positive() { return cssColor('--cs-positive', '#a7cf87'); },

    /** Rotten/Fresh retain the application's sentiment meaning. */
    get rotten() { return this.negative; },
    get fresh() { return this.positive; },
    get labelBorder() { return this.surface; },

    /** Equal-measure bars use one brand hue; category labels carry identity. */
    get metricBar() { return this.accent; },
    get metricBarBorder() { return this.accentButton; },
    get metricBarHover() { return this.accentStrong; },
    get split() { return [this.metricBar, this.metricBar, this.metricBar]; },
    get splitBorder() { return [this.metricBarBorder, this.metricBarBorder, this.metricBarBorder]; },
  };

  function labelColors() {
    return [colors.rotten, colors.fresh];
  }

  function labelDataset(data) {
    return {
      labels: ['Rotten (negative)', 'Fresh (positive)'],
      datasets: [{
        data: data,
        backgroundColor: labelColors(),
        borderColor: colors.labelBorder,
        borderWidth: 3,
        hoverOffset: 5,
      }],
    };
  }

  function splitBarDataset(train, val, test) {
    return {
      labels: ['Training', 'Validation', 'Test'],
      datasets: [{
        label: 'Sample count',
        data: [train, val, test],
        backgroundColor: colors.metricBar,
        borderColor: colors.metricBarBorder,
        borderWidth: 1.5,
        borderRadius: 5,
        maxBarThickness: 88,
      }],
    };
  }

  function metricsBarDataset(acc, f1, precision, recall, rocAuc, averagePrecision) {
    const labels = ['Accuracy', 'F1', 'Precision', 'Recall'];
    const data = [acc, f1, precision, recall];
    if (typeof rocAuc === 'number' && Number.isFinite(rocAuc)) {
      labels.push('ROC-AUC');
      data.push(rocAuc);
    }
    if (typeof averagePrecision === 'number' && Number.isFinite(averagePrecision)) {
      labels.push('AP');
      data.push(averagePrecision);
    }
    return {
      labels,
      datasets: [{
        label: 'Score (%)',
        data,
        backgroundColor: colors.metricBar,
        borderColor: colors.metricBarBorder,
        borderWidth: 1.5,
        borderRadius: 5,
        maxBarThickness: 72,
        hoverBackgroundColor: colors.metricBarHover,
      }],
    };
  }

  function barScales(yMax) {
    const y = {
      beginAtZero: true,
      grid: { color: colors.grid, drawBorder: false },
      ticks: { color: colors.tick, font: { size: 11 } },
      title: { display: false },
    };
    if (yMax != null) y.max = yMax;
    return {
      y,
      x: {
        grid: { display: false },
        ticks: { color: colors.tick, font: { size: 11 } },
      },
    };
  }

  function legendBottom() {
    return {
      position: 'bottom',
      labels: {
        color: colors.legend,
        padding: 14,
        usePointStyle: true,
        pointStyle: 'circle',
        font: { size: 12, weight: '500' },
      },
    };
  }

  function tooltipOptions() {
    return {
      backgroundColor: cssColor('--cs-bg-raised', '#111318'),
      titleColor: colors.paper,
      bodyColor: colors.muted,
      borderColor: colors.accent,
      borderWidth: 1,
      padding: 11,
      cornerRadius: 6,
      displayColors: true,
    };
  }

  function baseOptions(type, extra) {
    const options = {
      responsive: true,
      maintainAspectRatio: false,
      color: colors.legend,
      plugins: {
        legend: type === 'pie' || type === 'doughnut' ? legendBottom() : { display: false },
        tooltip: { ...tooltipOptions() },
      },
    };

    if (type === 'bar') {
      options.scales = barScales();
      options.plugins.tooltip.callbacks = {
        label: function (context) {
          const value = context.parsed.y;
          if (typeof value !== 'number') return String(value);
          return context.dataset.label === 'Score (%)'
            ? context.label + ': ' + value.toFixed(2) + '%'
            : context.label + ': ' + Math.round(value).toLocaleString();
        },
      };
    }
    if (type === 'pie' || type === 'doughnut') {
      options.layout = { padding: 8 };
      options.plugins.tooltip.callbacks = {
        label: function (context) {
          const values = context.dataset.data || [];
          const total = values.reduce(function (sum, value) { return sum + Number(value || 0); }, 0);
          const value = Number(context.raw || 0);
          const share = total ? (value / total) * 100 : 0;
          return context.label + ': ' + value.toLocaleString() + ' (' + share.toFixed(1) + '%)';
        },
      };
    }

    if (extra) {
      const defaultPlugins = options.plugins;
      Object.assign(options, extra);
      if (extra.plugins) {
        options.plugins = Object.assign({}, defaultPlugins, extra.plugins);
        if (defaultPlugins.tooltip || extra.plugins.tooltip) {
          options.plugins.tooltip = Object.assign(
            {},
            defaultPlugins.tooltip || tooltipOptions(),
            extra.plugins.tooltip || {}
          );
          if (defaultPlugins.tooltip && extra.plugins.tooltip && defaultPlugins.tooltip.callbacks && extra.plugins.tooltip.callbacks) {
            options.plugins.tooltip.callbacks = Object.assign(
              {},
              defaultPlugins.tooltip.callbacks,
              extra.plugins.tooltip.callbacks
            );
          }
        }
      }
    }
    return options;
  }

  function themeDataset(chart, dataset) {
    const label = String(dataset.label || '');
    const labels = (chart.data.labels || []).map(function (value) { return String(value).toLowerCase(); });
    const hasSentimentClasses = labels.some(function (value) { return value.indexOf('rotten') >= 0; }) &&
      labels.some(function (value) { return value.indexOf('fresh') >= 0; });

    if (hasSentimentClasses) {
      dataset.backgroundColor = labelColors();
      dataset.borderColor = colors.labelBorder;
      return;
    }
    if (Array.isArray(chart.$cinemaSentimentLabels)) {
      dataset.backgroundColor = chart.$cinemaSentimentLabels.map(function (label) {
        return Number(label) === 1 ? colors.fresh : colors.rotten;
      });
      dataset.borderColor = colors.labelBorder;
      return;
    }
    if (label === 'Sample count' || label === 'Score (%)') {
      dataset.backgroundColor = colors.metricBar;
      dataset.borderColor = colors.metricBarBorder;
      dataset.hoverBackgroundColor = colors.metricBarHover;
      return;
    }
    if (label === 'Rotten probability') {
      dataset.backgroundColor = colors.rotten;
      dataset.borderColor = colors.labelBorder;
      return;
    }
    if (label === 'Fresh probability') {
      dataset.backgroundColor = colors.fresh;
      dataset.borderColor = colors.labelBorder;
      return;
    }
    const seriesColors = {
      ROC: colors.accent,
      'PR curve': colors.accent,
      'Model calibration': colors.accent,
      F1: colors.accent,
      Precision: colors.positive,
      Recall: colors.accentStrong,
      Chance: colors.muted,
      'Perfect calibration': colors.muted,
    };
    if (seriesColors[label]) {
      dataset.borderColor = seriesColors[label];
      if (dataset.fill) dataset.backgroundColor = withAlpha(seriesColors[label], 0.14);
    }
  }

  function refreshExistingCharts() {
    if (typeof global.Chart === 'undefined') return;
    applyChartDefaults();
    Object.values(global.Chart.instances || {}).forEach(function (chart) {
      chart.options.color = colors.legend;
      if (chart.options.plugins && chart.options.plugins.legend && chart.options.plugins.legend.labels) {
        chart.options.plugins.legend.labels.color = colors.legend;
      }
      if (chart.options.plugins && chart.options.plugins.tooltip) {
        Object.assign(chart.options.plugins.tooltip, tooltipOptions());
      }
      Object.values(chart.options.scales || {}).forEach(function (scale) {
        if (scale.ticks) scale.ticks.color = colors.tick;
        if (scale.grid && scale.grid.display !== false) scale.grid.color = colors.grid;
        if (scale.title && scale.title.display) scale.title.color = colors.muted;
      });
      (chart.data.datasets || []).forEach(function (dataset) { themeDataset(chart, dataset); });
      chart.update('none');
    });
  }

  function applyChartDefaults() {
    if (typeof global.Chart === 'undefined') return;
    global.Chart.defaults.color = colors.legend;
    global.Chart.defaults.borderColor = colors.grid;
    global.Chart.defaults.font.family = 'Inter, "Avenir Next", "Segoe UI", system-ui, sans-serif';
    if (global.Chart.defaults.plugins && global.Chart.defaults.plugins.legend) {
      global.Chart.defaults.plugins.legend.labels.color = colors.legend;
    }
    if (global.Chart.defaults.plugins.tooltip) {
      Object.assign(global.Chart.defaults.plugins.tooltip, tooltipOptions());
    }
  }

  function watchTheme() {
    if (!global.MutationObserver || !global.document) return;
    const observer = new MutationObserver(function (changes) {
      if (changes.some(function (change) { return change.attributeName === 'data-theme'; })) {
        requestAnimationFrame(refreshExistingCharts);
      }
    });
    observer.observe(global.document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme'],
    });
  }

  if (typeof document !== 'undefined') {
    const boot = function () {
      applyChartDefaults();
      watchTheme();
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot, { once: true });
    else boot();
  }

  global.CinemaChart = {
    colors,
    labelColors,
    labelDataset,
    splitBarDataset,
    metricsBarDataset,
    barScales,
    legendBottom,
    baseOptions,
    tooltipOptions,
    withAlpha,
    applyChartDefaults,
    refreshExistingCharts,
  };
})(typeof window !== 'undefined' ? window : globalThis);
