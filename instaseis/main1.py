import argparse
import os

import instaseis
import matplotlib.pyplot as plt
from matplotlib.dates import AutoDateLocator, DateFormatter
from matplotlib.ticker import MaxNLocator
from matplotlib.widgets import SpanSelector
from obspy import UTCDateTime, read
from real_data import load_real_zne

_here = os.path.dirname(os.path.abspath(__file__))

INSTASEIS_URL = 'https://vvwdh8db-8000.eun1.devtunnels.ms/'
DEFAULT_MSEED_OUT = 'Model_155_30_30s_DISP.mseed'

origin = UTCDateTime('2022-02-03 08:04:36')

FREQMIN = 0.143
FREQMAX = 0.333
CORNERS = 4
CHANNELS = ('BHU', 'BHV', 'BHW')

stla = 4.502
stlo = 135.62

evlo = 165.86
evla = 3.39
evdp = 30.0
evdp_m = evdp * 1000.
dip = 24
strike = 197
rake = -68
m0 = 44.2e10


def _parse_args():
    p = argparse.ArgumentParser(
        description='Plot InSight synthetics vs observed. '
                    'Pass --mseed to skip the Instaseis server and load synthetics from file.'
    )
    p.add_argument(
        '--mseed',
        metavar='FILE',
        help='MiniSEED with synthetic Z/N/E traces (skips Instaseis). '
             'If the file was written by this script it is already bandpass-filtered.',
    )
    p.add_argument(
        '--filter-mseed',
        action='store_true',
        help='Apply the same bandpass to traces loaded with --mseed '
             '(do not use this on files this script already filtered).',
    )
    p.add_argument(
        '--db',
        default=INSTASEIS_URL,
        help='Instaseis database URL or local path (ignored if --mseed is set).',
    )
    return p.parse_args()


def _load_synthetics_from_mseed(path, apply_filter=False):
    st = read(path)
    print(f'Loaded synthetics from {path}')
    for tr in st:
        print(tr)
    if apply_filter:
        st.filter('bandpass', freqmin=FREQMIN, freqmax=FREQMAX,
                  corners=CORNERS, zerophase=True)
    return st


def _compute_synthetics(db_url):
    db = instaseis.open_db(db_url)
    print(db)
    source = instaseis.Source.from_strike_dip_rake(
        latitude=evla, longitude=evlo, depth_in_m=evdp_m,
        strike=strike, dip=dip, rake=rake, M0=m0,
    )
    receiver = instaseis.Receiver(
        latitude=stla, longitude=stlo, network='XB', station='ELYSE',
    )
    st = db.get_seismograms(
        source=source, receiver=receiver, components='ZNE',
        kind='displacement', dt=0.05,
    )
    for tr in st:
        tr.stats.starttime = origin
        print(tr)
    st.filter('bandpass', freqmin=FREQMIN, freqmax=FREQMAX,
              corners=CORNERS, zerophase=True)
    out = os.path.join(_here, DEFAULT_MSEED_OUT)
    st.write(out, format='mseed')
    print(f'Wrote synthetics: {out}')
    return st


args = _parse_args()
if args.mseed:
    st = _load_synthetics_from_mseed(args.mseed, apply_filter=args.filter_mseed)
else:
    st = _compute_synthetics(args.db)

print("Downloading real InSight data…")
real = load_real_zne(origin, freqmin=FREQMIN, freqmax=FREQMAX, corners=CORNERS, channels=CHANNELS)
if real is None:
    print("Proceeding without real data.")

# 'combined' | 'synthetic' | 'real' | 'all'
PLOT_MODE = 'combined'

# Shift synthetic trace in time (seconds). Positive → later, negative → earlier.
SYNTHETIC_TIME_SHIFT = -7

components = [ 'N', 'E','Z']


def _seconds_to_mpl(t_s):
    """Convert seconds relative to origin into matplotlib date numbers."""
    return origin.matplotlib_date + t_s / 86400.0


def _make_figure(title_suffix, show_synthetic, show_real):
    fig, axes = plt.subplots(3, 1, figsize=(12, 7), sharex=True)
    xlim = None

    dual_scale = show_synthetic and show_real and real is not None

    for ax, comp in zip(axes, components):
        tr = st.select(component=comp)[0]
        times = _seconds_to_mpl(tr.times(reftime=origin) + SYNTHETIC_TIME_SHIFT)
        lines, labels = [], []

        if show_synthetic:
            syn_label = f'Synthetic (shift={SYNTHETIC_TIME_SHIFT:+.1f}s)' if SYNTHETIC_TIME_SHIFT else 'Synthetic'
            ln, = ax.plot(times, tr.data * 1e9, color='black', linewidth=0.8, label=syn_label)
            lines.append(ln)
            labels.append(syn_label)
            syn_span = (times[0], times[-1])
            xlim = syn_span if xlim is None else (min(xlim[0], syn_span[0]), max(xlim[1], syn_span[1]))
            if dual_scale:
                ax.tick_params(axis='y', labelcolor='black')

        if show_real and real is not None:
            t_real, d_real = real[comp]
            # Drop the pre-event window so observed and synthetic share origin as t=0.
            post = t_real >= 0
            t_real = _seconds_to_mpl(t_real[post])
            d_real = d_real[post]
            # Real amplitudes can be orders of magnitude larger than the synthetic's,
            # so give it its own y-axis to keep waveform shape/timing comparable.
            real_ax = ax.twinx() if dual_scale else ax
            ln, = real_ax.plot(t_real, d_real * 1e9, color='red', linewidth=0.8, alpha=0.7, label='Observed')
            lines.append(ln)
            labels.append('Observed')
            real_span = (t_real[0], t_real[-1])
            xlim = real_span if xlim is None else (min(xlim[0], real_span[0]), max(xlim[1], real_span[1]))
            if dual_scale:
                real_ax.tick_params(axis='y', labelcolor='red')
                real_ax.set_ylabel('Observed (nm)', fontsize=9, color='red')

        ax.set_ylabel(f'{comp}\n(nm)', fontsize=10)
        ax.axhline(0, color='gray', linewidth=0.5, linestyle='--')
        ax.grid(True, alpha=0.3)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=12))
        if dual_scale:
            real_ax.yaxis.set_major_locator(MaxNLocator(nbins=12))
        ax.set_xlim(*xlim)
        ax.legend(lines, labels, loc='upper right', fontsize=8)

    axes[-1].xaxis.set_major_locator(AutoDateLocator())
    axes[-1].xaxis.set_major_formatter(DateFormatter('%H:%M:%S'))
    axes[-1].set_xlabel('Time (UTC)', fontsize=10)
    fig.suptitle(
        f'InSight ELYSE — Mars S1222a  |  {origin.strftime("%Y-%m-%d %H:%M:%S")} UTC\n'
        f'Strike/Dip/Rake: {strike}/{dip}/{rake}  |  Depth: {evdp} km  |  Model1'
        + (f'  |  {title_suffix}' if title_suffix else ''),
        fontsize=11
    )
    fig.tight_layout()

    # Drag-select a region on any subplot to zoom the (shared) time axis in;
    # double-click anywhere on the figure to reset back to the full view.
    full_xlim = xlim

    def _on_select(xmin, xmax):
        if xmin == xmax:
            return
        axes[-1].set_xlim(xmin, xmax)
        fig.canvas.draw_idle()

    def _on_click(event):
        if event.dblclick:
            axes[-1].set_xlim(*full_xlim)
            fig.canvas.draw_idle()

    fig._span_selectors = [
        SpanSelector(ax, _on_select, 'horizontal', useblit=True,
                     props=dict(alpha=0.2, facecolor='tab:blue'))
        for ax in axes
    ]
    fig.canvas.mpl_connect('button_press_event', _on_click)

    return fig


def _save_and_show(fig, suffix=''):
    name = 'seismograms' + (f'_{suffix}' if suffix else '') + '.png'
    out = os.path.join(_here, name)
    fig.savefig(out, dpi=150)
    print(f'Saved: {out}')


modes = {
    'combined':  [('',          True,  True)],
    'synthetic': [('Synthetic', True,  False)],
    'real':      [('Observed',  False, True)],
    'all':       [('',          True,  True),
                  ('Synthetic', True,  False),
                  ('Observed',  False, True)],
}

for title_suffix, show_syn, show_real in modes[PLOT_MODE]:
    fig = _make_figure(title_suffix, show_syn, show_real)
    _save_and_show(fig, suffix=title_suffix.lower())

plt.show()