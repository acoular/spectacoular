# ------------------------------------------------------------------------------
# Copyright (c) Acoular Development Team.
# ------------------------------------------------------------------------------
"""Tests for public API properties replacing private-member accesses."""

from pathlib import Path

import acoular as ac
from spectacoular.apps.measurement_app.acoular_future.spectra import (
    CSMInOut,
    PowerSpectraSetCSM,
)
from spectacoular.apps.measurement_app.acoular_future.tbeamform import BeamformerFreqTime
from spectacoular.dprocess import MicGeomPresenter
from spectacoular.layouts import MicGeomComponent

import numpy as np
import pytest
from bokeh.models.renderers import GlyphRenderer
from bokeh.plotting import figure
from traits.api import TraitError


def _make_mic_presenter():
    micgeofile = Path(ac.__file__).parent / 'xml' / 'array_64.xml'
    mics = ac.MicGeom(file=micgeofile)
    return MicGeomPresenter(source=mics)


class _StubCSMInOut(CSMInOut):
    """Deterministic CSMInOut double that updates frequencies across yielded blocks."""

    def fftfreq(self):
        return np.array([self.center_freq], dtype=float)

    def result(self, num=1):
        del num
        n_mics = self.source.num_channels
        csm = np.eye(n_mics, dtype=complex)[np.newaxis, :, :]
        for freq in (500.0, 1000.0):
            self.center_freq = freq
            yield csm


def test_mic_geom_component_glyph_renderer_property():
    """Verify MicGeomComponent exposes a read-only glyph_renderer synced with its figure."""
    component = MicGeomComponent()
    if component.glyph_renderer is not None:
        pytest.fail('Expected glyph_renderer to be None before presenter and figure are bound.')

    fig1 = figure()
    presenter = _make_mic_presenter()
    component = MicGeomComponent(presenter=presenter, figure=fig1)

    renderer1 = component.glyph_renderer
    if not isinstance(renderer1, GlyphRenderer):
        pytest.fail(f'Expected GlyphRenderer instance, got {type(renderer1).__name__}.')
    if renderer1 not in fig1.renderers:
        pytest.fail('Expected glyph_renderer to be registered on the attached figure.')

    # Re-attaching a new figure must update glyph_renderer accordingly.
    fig2 = figure()
    component.figure = fig2
    renderer2 = component.glyph_renderer
    if not isinstance(renderer2, GlyphRenderer) or renderer2 is renderer1:
        pytest.fail('Expected glyph_renderer to update when figure is reassigned.')
    if renderer2 not in fig2.renderers:
        pytest.fail('Expected updated glyph_renderer to be registered on the new figure.')

    # glyph_renderer is read-only.
    with pytest.raises(TraitError):
        component.glyph_renderer = renderer1


def test_power_spectra_set_csm_frequencies_property():
    """Verify PowerSpectraSetCSM.frequencies supports init, update, coercion, and fftfreq()."""
    initial_freqs = np.array([0.0, 250.0, 500.0])
    ps = PowerSpectraSetCSM(
        block_size=128,
        sample_freq=1000.0,
        frequencies=initial_freqs,
        indices=np.array([0, 1, 2]),
    )
    if not np.array_equal(ps.frequencies, initial_freqs):
        pytest.fail('Initial frequencies property did not match constructor argument.')
    if not np.array_equal(ps.fftfreq(), initial_freqs):
        pytest.fail('fftfreq() did not return the frequencies set at initialization.')

    # Updating frequencies (including list coercion via CArray) updates fftfreq().
    updated_freqs = [100.0, 200.0, 300.0]
    ps.frequencies = updated_freqs
    if not isinstance(ps.frequencies, np.ndarray):
        pytest.fail('Expected frequencies to coerce sequence input to a NumPy ndarray.')
    if not np.array_equal(ps.fftfreq(), np.asarray(updated_freqs)):
        pytest.fail('fftfreq() did not reflect updated frequencies.')


def test_beamformer_freq_time_updates_frequencies_via_public_property():
    """Verify BeamformerFreqTime updates PowerSpectraSetCSM.frequencies each yielded block."""
    mics = ac.MicGeom(
        pos_total=np.array(
            [
                [-0.1, 0.1, -0.1, 0.1],
                [-0.1, -0.1, 0.1, 0.1],
                [0.0, 0.0, 0.0, 0.0],
            ]
        )
    )
    ts = ac.TimeSamples(data=np.zeros((128, mics.num_mics)), sample_freq=2048.0)
    csm_source = _StubCSMInOut(source=ts, block_size=128, band_width=1, center_freq=250.0)

    grid = ac.RectGrid(x_min=-0.2, x_max=0.2, y_min=-0.2, y_max=0.2, z=0.5, increment=0.2)
    steer = ac.SteeringVector(grid=grid, mics=mics)
    bf_base = ac.BeamformerBase(steer=steer, r_diag=True, cached=False)

    bft = BeamformerFreqTime(source=csm_source, beamformer=bf_base, steer=steer)
    seen_freqs = []
    for block in bft.result(num=1):
        result_array = np.asarray(block[0])
        if result_array.shape != (grid.size,):
            pytest.fail(f'Unexpected beamforming result shape {result_array.shape}, expected {(grid.size,)}.')
        if not np.all(np.isfinite(result_array)):
            pytest.fail('Expected finite beamforming output values.')
        if not isinstance(bf_base.freq_data, PowerSpectraSetCSM):
            pytest.fail('Expected beamformer.freq_data to be a PowerSpectraSetCSM instance.')
        seen_freqs.append(bf_base.freq_data.frequencies.copy())
        if not np.array_equal(bf_base.freq_data.fftfreq(), bf_base.freq_data.frequencies):
            pytest.fail('PowerSpectraSetCSM.fftfreq() diverged from frequencies property.')

    expected_freqs = [np.array([500.0]), np.array([1000.0])]
    if len(seen_freqs) != len(expected_freqs) or not all(
        np.array_equal(actual, expected) for actual, expected in zip(seen_freqs, expected_freqs, strict=True)
    ):
        pytest.fail(f'Expected per-block frequencies {expected_freqs}, got {seen_freqs}.')
