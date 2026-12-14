"""Standalone OOXML estimate. Only generated arithmetic is ever written as a formula."""
import ast
from dataclasses import dataclass
import math
import re
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from .takeoff_model import HEADERS, SUMMARY_HEADERS, Assembly, _parse, cost_summary, unit_text


_MAIN = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
_PKG = 'http://schemas.openxmlformats.org/package/2006/'
_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.'
_NORMAL, _HEADER, _COST, _INPUT, _RATE, _PERCENT = range(6)
_STYLES = f'''<styleSheet xmlns="{_MAIN}">
<numFmts count="2"><numFmt numFmtId="164" formatCode="#,##0.00##"/>
<numFmt numFmtId="165" formatCode="0.00%"/></numFmts>
<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>
<font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Calibri"/></font></fonts>
<fills count="4"><fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF19505C"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFD9F3FA"/></patternFill></fill></fills>
<borders count="1"><border/></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="6"><xf xfId="0"/><xf xfId="0" fontId="1" fillId="2" applyFont="1" applyFill="1"/>
<xf xfId="0" numFmtId="4" applyNumberFormat="1"/>
<xf xfId="0" fillId="3" applyFill="1"/>
<xf xfId="0" fillId="3" applyFill="1" numFmtId="164" applyNumberFormat="1"/>
<xf xfId="0" fillId="3" applyFill="1" numFmtId="165" applyNumberFormat="1"/></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'''


def _col(n):
    letters = ''
    while n:
        n, digit = divmod(n - 1, 26)
        letters = chr(65 + digit) + letters
    return letters


@dataclass
class _Cell:
    value: object
    style: int = _NORMAL
    formula: str = ''

    def xml(self, address):
        attrs = f'r="{address}" s="{self.style}"'
        if self.formula:
            attrs += ' t="str"' if isinstance(self.value, str) else ''
            return f'<c {attrs}><f>{escape(self.formula)}</f><v>{escape(str(self.value))}</v></c>'
        if type(self.value) in (int, float) and math.isfinite(self.value):
            return f'<c {attrs}><v>{self.value}</v></c>'
        # Literal inline strings, including labels starting with '=' or looking like Excel escapes.
        text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]', '�', str(self.value))
        text = re.sub(r'_(?=x[0-9a-fA-F]{4}_)', '_x005F_', text[:32767])
        return f'<c {attrs} t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>'


def _header(labels):
    return [_Cell(label, _HEADER) for label in labels]


def _sheet(out, widths, rows):
    def write(s):
        out.write(s.encode('utf-8'))

    write(f'<worksheet xmlns="{_MAIN}"><sheetViews><sheetView workbookViewId="0">'
          '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
          '</sheetView></sheetViews><cols>')
    for i, width in enumerate(widths, 1):
        write(f'<col min="{i}" max="{i}" width="{width}" hidden="{int(not width)}" customWidth="1"/>')
    write('</cols><sheetData>')
    for i, row in enumerate(rows, 1):
        write(f'<row r="{i}">')
        for j, cell in enumerate(row, 1):
            if not isinstance(cell, _Cell):
                cell = _Cell(cell)
            write(cell.xml(f'{_col(j)}{i}'))
        write('</row>')
    write('</sheetData></worksheet>')


def _relationships(entries):
    links = ''.join(f'<Relationship Id="rId{i}" Type="{_REL}/{kind}" Target="{path}"/>'
                    for i, (kind, path) in enumerate(entries, 1))
    return f'<Relationships xmlns="{_PKG}relationships">{links}</Relationships>'


def _workbook(path, sheets):
    with ZipFile(path, 'w', compression=ZIP_DEFLATED) as book:
        book.writestr('_rels/.rels', _relationships([('officeDocument', 'xl/workbook.xml')]))
        links, tabs = [], []
        for i, (name, widths, rows) in enumerate(sheets, 1):
            part = f'worksheets/sheet{i}.xml'
            links.append(('worksheet', part))
            tabs.append(f'<sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>')
            with book.open('xl/' + part, 'w') as out:
                _sheet(out, widths, rows)
        links.append(('styles', 'styles.xml'))
        book.writestr('xl/styles.xml', _STYLES)
        book.writestr('xl/_rels/workbook.xml.rels', _relationships(links))
        book.writestr('xl/workbook.xml', f'<workbook xmlns="{_MAIN}" xmlns:r="{_REL}"><sheets>'
                      + ''.join(tabs) + '</sheets><calcPr calcMode="auto" fullCalcOnLoad="1"/></workbook>')
        overrides = ''.join(f'<Override PartName="/xl/{part}" ContentType="{_TYPE}{kind}+xml"/>'
                            for kind, part in links + [('sheet.main', 'workbook.xml')])
        book.writestr('[Content_Types].xml', f'<Types xmlns="{_PKG}content-types">'
                      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                      '<Default Extension="xml" ContentType="application/xml"/>' + overrides + '</Types>')


def _rates(rates):
    yield _header(['Assembly', 'Subject', 'Kind', 'Unit', 'Material / unit', 'Waste', 'Labor / unit', 'Incl. waste / unit'])
    for i, a in enumerate(rates, 2):
        yield [a.name, a.subject, a.kind, unit_text(a.kind, a.unit), _Cell(a.material, _RATE),
               _Cell(a.waste_pct / 100, _PERCENT), _Cell(a.labor, _RATE),
               _Cell(float(a.adjusted_material), _NORMAL, f'E{i}*(1+F{i})')]


def _custom_formula(expr, refs):
    """Compile the same restricted expression tree as the PDF model, never raw user text."""
    ops = {ast.Add: '+', ast.Sub: '-', ast.Mult: '*', ast.Div: '/', ast.USub: '-', ast.UAdd: '+'}

    def emit(node):
        if isinstance(node, ast.Constant):
            return str(float(node.value))
        if isinstance(node, ast.Name):
            return refs[node.id]
        left = '' if isinstance(node, ast.UnaryOp) else emit(node.left)
        right = emit(node.operand if isinstance(node, ast.UnaryOp) else node.right)
        return f'({left}{ops[type(node.op)]}{right})'

    try:
        tree, names = _parse(expr)
        arithmetic = emit(tree)
        if names:
            cells = ','.join(refs[name] for name in sorted(names))
            arithmetic = f'IF(COUNT({cells})={len(names)},{arithmetic},"#ERR")'
        return f'IFERROR({arithmetic},"#ERR")'
    except (KeyError, ValueError, TypeError, RecursionError):
        return ''


def _details(priced, columns, ranges, ids):
    yield _header(HEADERS + [c['name'] for c in columns] + ['Space ID', 'Subject ID'])
    for i, (target, row) in enumerate(priced, 2):
        cells = row[:7]
        cells[5] = _Cell(row[5], _INPUT)
        first, last = ranges[target]
        if not cells[6]:
            cells[6] = '(No assembly)'
        for col, cost in zip('HG', row[7:9]):
            formula = f'ROUND(F{i}*SUM(Rates!${col}${first}:${col}${last}),2)'
            cells.append(_Cell(cost, _COST, formula))
        cells.append(_Cell(row[9], _COST, f'ROUND(H{i}+I{i},2)'))
        refs = {c['name']: f'{_col(j)}{i}' for j, c in enumerate(columns, 11)
                if c['type'] in ('number', 'formula')}
        refs['Value'] = f'F{i}'
        for c, value in zip(columns, row[10:]):
            if c['type'] == 'formula':
                cells.append(_Cell(value, _NORMAL, _custom_formula(c.get('formula'), refs)))
            else:
                cells.append(_Cell(value, _INPUT if c['type'] == 'number' else _NORMAL))
        yield cells + [ids[0][row[1]], ids[1][row[2]]]


def _summary(data, summaries, id_columns):
    labels = ['Items', 'No assembly', *SUMMARY_HEADERS[2:]]
    yield _header(['Estimate', *labels])
    last = max(2, len(data) + 1)
    totals = [_Cell(round(math.fsum(row[j] for row in data), 2), _COST, f'ROUND(SUM(Takeoff!{col}2:{col}{last}),2)')
              for j, col in enumerate('HIJ', 7)]
    yield ['All measurements', len(data), sum(not r[6] for r in data), *totals]
    yield []
    yield ['Edit blue cells on Takeoff (quantities) and Rates (unit costs and material waste).']
    yield ['Assignments are fixed. No assembly? Fill the zero rate for that subject and unit on Rates.']
    for by, groups, key in zip(('Space', 'Subject'), summaries, id_columns):
        yield []
        yield _header([by, *labels])
        for k, (label, n, missing, *amounts) in enumerate(groups, 1):
            costs = [_Cell(amount, _COST, f'ROUND(SUMIF(Takeoff!${key}$2:${key}${last},{k},Takeoff!{col}2:{col}{last}),2)')
                     for col, amount in zip('HIJ', amounts)]
            yield [label or '(Unassigned)', n, missing, *costs]


def write_estimate(path, rates, columns, priced):
    # Keep matching rates contiguous so stacked assemblies need only one bounded range.
    groups = {}
    for rate in rates:
        groups.setdefault(rate.target, []).append(rate)
    # Even a drawing with no pricing yet should be ready to estimate in Excel.
    for target, _ in priced:
        if target not in groups:
            groups[target] = [Assembly('(No assembly)', *target, 0, 0)]
    rates, ranges = [], {}
    for target, group in groups.items():
        start = len(rates) + 2
        rates.extend(group)
        ranges[target] = start, len(rates) + 1
    data = [row for _, row in priced]
    summaries = [cost_summary(data, by) for by in ('Space', 'Subject')]
    # Numeric IDs avoid Excel's wildcard, case folding and numeric-string SUMIF rules.
    ids = [{row[0]: i for i, row in enumerate(groups, 1)} for groups in summaries]
    id_columns = [_col(len(HEADERS) + len(columns) + i) for i in (1, 2)]
    if max(len(data) + 1, len(rates) + 1, 9 + sum(map(len, summaries))) > 1048576 or len(columns) + 12 > 16384:
        raise ValueError('Estimate exceeds Excel worksheet limits. Export CSV instead.')
    _workbook(path, [
        ('Summary', [32, 12, 17, 18, 18, 18], _summary(data, summaries, id_columns)),
        ('Takeoff', [9, 22, 24, 15, 10, 16, 30, 16, 16, 16] + [18] * len(columns) + [0, 0],
         _details(priced, columns, ranges, ids)),
        ('Rates', [28, 24, 15, 10, 18, 13, 17, 21], _rates(rates)),
    ])
