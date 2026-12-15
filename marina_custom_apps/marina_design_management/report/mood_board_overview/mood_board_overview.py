"""Standard report shell around the shared permission-scoped visual report."""
from html import escape

import frappe
from marina_custom_apps.design_management.collection_report import report_context


def execute(filters=None):
    filters = filters or {}
    columns = [
        {'fieldname': 'design_code', 'label': 'Design Code', 'fieldtype': 'Link', 'options': 'Design Code', 'width': 160},
        {'fieldname': 'mood_board', 'label': 'Mood Board', 'fieldtype': 'Data', 'width': 220},
        {'fieldname': 'milestones', 'label': 'Current Milestones', 'fieldtype': 'Data', 'width': 350},
        {'fieldname': 'final_category', 'label': 'Final Fashion Category', 'fieldtype': 'Data', 'width': 160},
        {'fieldname': 'final_subcategory', 'label': 'Final Fashion Subcategory', 'fieldtype': 'Data', 'width': 165},
        {'fieldname': 'final_count', 'label': 'Final Product Count', 'fieldtype': 'Int', 'width': 140},
        {'fieldname': 'planned_quantity', 'label': 'Planned Qty (Once)', 'fieldtype': 'Int', 'width': 130},
        {'fieldname': 'production_currency', 'label': 'Production Currency', 'fieldtype': 'Data', 'width': 130},
        {'fieldname': 'planned_cost', 'label': 'Planned Direct Cost (Once)', 'fieldtype': 'Currency',
         'options': 'production_currency', 'width': 160},
    ]
    selected = {key: filters.get(key) for key in ('year', 'season', 'collection', 'drop', 'mood_boards')}
    if not any(selected.values()):
        return columns, [], 'Select Year, Season, Collection, Drop or Mood Board above, then click Run Report.'
    context = report_context(**selected)
    html = frappe.render_template('templates/design_collection_report.html', context)
    message = ('<iframe class="marina-mood-board-preview" title="Mood Board Overview" '
               'style="width:100%;height:78vh;border:0;display:block" srcdoc="' + escape(html, quote=True) + '"></iframe>')
    # Keep real rows for standard export; show the visual report on screen.
    rows = [{'design_code': design['name'], 'mood_board': board['title'],
             'milestones': design['milestone_caption'],
             'final_category': design['final_category'], 'final_subcategory': design['final_subcategory'],
             'final_count': design['final_count'],
             'planned_quantity': design.get('production_total_qty') if design['final_count'] else 0,
             'production_currency': design.get('production_currency') if design['final_count'] else '',
             'planned_cost': design.get('production_total_cost') if design['final_count'] else 0}
            for board in context['boards'] for page in board['pages'] for design in page]
    return columns, rows, message
