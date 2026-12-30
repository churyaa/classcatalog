"""Run against repository frontend; Node exercises actual extracted functions if installed."""
from pathlib import Path
import shutil
import subprocess
import pytest

STATIC = Path(__file__).resolve().parents[1] / 'src/classcatalog/static'

def test_rollover_ui_wiring():
    js=(STATIC/'app.js').read_text(encoding='utf-8')
    html=(STATIC/'index.html').read_text(encoding='utf-8')
    assert 'const terms = catalogDisplayTerms(options.terms);' in js
    assert 'state.options = { ...options, terms };' in js
    assert 'isActiveCatalogTerm(section.term) && !isHiddenFavoriteSection(section)' in js
    assert 'Object.values(readSchedule()).filter((section) => section && isActiveCatalogTerm(section.term))' in js
    assert 'semesterrollover=1' in html
    assert 'state.selectedTerm = currentAcademicTerm(terms);' in js

@pytest.mark.skipif(not shutil.which('node'), reason='Node not installed')
def test_term_order_and_default():
    js=(STATIC/'app.js').read_text(encoding='utf-8')
    functions=js[js.index('function academicTermKey('):js.index('function preferredCampusForTerm(')]
    subprocess.run(['node','-e', functions+'''
const assert = require('node:assert/strict');
const state = {options: {terms: ['Spring 2027','Winter 2027','Summer 2027']}};
const terms = ['Winter 2027','Spring 2027','Summer 2027'];
assert.deepEqual(catalogDisplayTerms(terms), ['Spring 2027','Winter 2027','Summer 2027']);
assert.equal(currentAcademicTerm(terms,new Date(2026,11,30)), 'Spring 2027');
assert.equal(currentAcademicTerm(terms,new Date(2027,0,1)), 'Spring 2027');
assert.equal(currentAcademicTerm(['Fall 2027'],new Date(2027,8,1)), 'Fall 2027');
assert.deepEqual(catalogDisplayTerms(['Fall 2027']), ['Fall 2027']);
assert.equal(isActiveCatalogTerm('Fall 2026'),false);
assert.equal(isActiveCatalogTerm('Spring 2027'),true);
assert.equal(isActiveCatalogTerm('Winter 2027'),true);
'''],check=True)
