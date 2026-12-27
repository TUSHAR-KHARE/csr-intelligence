"""Measured synthetic chart layout, shared by PDF and PNG."""
from copy import deepcopy

import pytest
from matplotlib.figure import Figure
from matplotlib.text import Text

from src.exports.pdf import chart_image
from src.exports.context import ExportUnavailable


@pytest.mark.parametrize('figsize,dpi', [((7.1, 3.1), 180), ((1416/240, 650/240), 240)])
@pytest.mark.parametrize('case', ['normal', 'zero', 'partial_zero', 'long', 'large'])
def test_doughnut_geometry_and_complete_literal_legend(monkeypatch, figsize, dpi, case):
    labels = ['Delivered', 'Pending', 'In Transit']
    values = ['75.6', '20.65', '23.22']
    if case == 'zero':
        values = ['0']*3
    if case == 'partial_zero':
        values = ['0', '20.65', '0']
    if case == 'long':
        labels = ['Synthetic long literal category $ABC$ '+str(i)+' X'*30 for i in range(3)]
    if case == 'large':
        values = ['1e50', '2e49', '0']
    chart = {'unit': 'MT', 'data': [{'label': label, 'value': value} for label, value in zip(labels, values)]}
    original = deepcopy(chart)
    save = Figure.savefig
    seen = []

    def inspect(figure, *args, **kwargs):
        figure.canvas.draw()
        renderer = figure.canvas.get_renderer()
        plot, legend_axes = figure.axes
        legend = legend_axes.get_legend()
        bounds = legend.get_window_extent(renderer)
        assert bounds.x0 > plot.bbox.x1 + 8
        assert bounds.x1 <= figure.bbox.x1
        assert bounds.y0 >= 0 and bounds.y1 <= figure.bbox.y1
        for marker in legend.legend_handles:
            assert not marker.get_window_extent(renderer).overlaps(plot.bbox)
        assert len(legend.legend_handles) == 3  # Zero categories remain represented.
        for label, item in zip(labels, legend.get_texts(), strict=True):
            assert ''.join(label.split()) in ''.join(item.get_text().split())
            assert not item.get_parse_math()
        seen.append(True)
        return save(figure, *args, **kwargs)

    monkeypatch.setattr(Figure, 'savefig', inspect)
    with chart_image('delivery_status', chart, chart['data'], figsize=figsize, dpi=dpi) as image:
        assert image.read(8) == b'\x89PNG\r\n\x1a\n'
    assert seen and chart == original


def test_unrepresentable_legend_fails_without_clipping():
    chart = {'unit': 'MT', 'data': [{'label': 'Synthetic '*1000, 'value': '1'}]}
    with pytest.raises(ExportUnavailable, match='pdf_chart_layout'):
        chart_image('delivery_status', chart, chart['data'])


@pytest.mark.parametrize('figsize,dpi', [((7.1, 3.1), 180), ((1416/240, 650/240), 240)])
def test_all_seven_canonical_chart_texts_fit_canvas(monkeypatch, app, figsize, dpi):
    from tests.test_excel import active
    _, _, _, analysis, _ = active(app)
    save = Figure.savefig
    count = []
    drawn = set()
    draw_text = Text.draw

    def paint(item, renderer):
        drawn.add(item)
        return draw_text(item, renderer)

    monkeypatch.setattr(Text, 'draw', paint)

    def inspect(figure, *args, **kwargs):
        drawn.clear()
        figure.canvas.draw()
        renderer = figure.canvas.get_renderer()
        # Axis objects also retain unused ticks outside their view interval;
        # inspect only text actually submitted to the canvas for painting.
        for item in drawn:
            if not item.get_visible() or not item.get_text():
                continue
            bounds = item.get_window_extent(renderer)
            assert bounds.x0 >= -1 and bounds.y0 >= -1
            assert bounds.x1 <= figure.bbox.x1+1 and bounds.y1 <= figure.bbox.y1+1
        for axes in figure.axes:
            legend = axes.get_legend()
            if legend is not None:
                bounds = legend.get_window_extent(renderer)
                assert all(not bounds.overlaps(patch.get_window_extent(renderer)) for patch in axes.patches)
        count.append(True)
        return save(figure, *args, **kwargs)

    monkeypatch.setattr(Figure, 'savefig', inspect)
    for key, chart in analysis['charts'].items():
        with chart_image(key, chart, chart['data'], figsize=figsize, dpi=dpi):
            pass
    assert len(count) == 7


from tests.test_excel import app  # Existing isolated synthetic Flask fixture.
