# You can set these variables from the command line.

# if you use CASA interpreter, set env:pythonbin first, e.g,
#	export pythonbin=${casa_dir}/bin/python3
PYTHON := $(if $(pythonbin),$(pythonbin),python3)

SPHINXOPTS    = -v -j auto
# SPHINXOPTS    = -v -j auto -b coverage
# SPHINXOPTS    = -v
SPHINXBUILD   = ${PYTHON} -msphinx
SPHINXPROJ    = pipeline_docs
SOURCEDIR     = source
BUILDDIR      = _build

# Put it first so that "make" without argument is like "make help".
help:
	@$(SPHINXBUILD) -M help "$(SOURCEDIR)" "$(BUILDDIR)" $(SPHINXOPTS) $(O)

.PHONY: help Makefile git_timeline html_docs html_fast latexpdf pdf_taskdocs

# Catch-all target: route all unknown targets to Sphinx using the new
# "make mode" option.  $(O) is meant as a shortcut for $(SPHINXOPTS).
%: Makefile
	@$(SPHINXBUILD) -M $@ "$(SOURCEDIR)" "$(BUILDDIR)" $(SPHINXOPTS) $(O)

# options:
#
#	html:			for html (do not refresh the costly apidoc)
#	latex:			for latex
#	pdf:			for latex+pdf
#	docs:			for both html and latex+pdf
#	pdf_taskdocs: 	make the Pipeline task reference manual pdf file: _build/latex/taskdocs.pdf

apidoc:
	@rm -rf ./source/_apidoc 
	@sphinx-apidoc -o ./source/_apidoc/ ../pipeline ../pipeline/recipes/*.py ../pipeline/run*pipeline.py


taskapidoc: 
	@rm -rf ./source/_apidoc 
	@sphinx-apidoc -o ./source/_apidoc/ ../pipeline ../pipeline/recipes/*.py ../pipeline/run*pipeline.py ../pipeline/domain/*.py ../pipeline/extern/*.py ../pipeline/infrastructure/*.py ../pipeline/qa/*.py ../pipeline/h*/heuristics/*.py ../pipeline/h*/tasks/*.py ../pipeline/h*/templates/*.py ../pipeline/h*/environment/*.py


git_timeline:
	@$(PYTHON) ../scripts/generate_git_timeline.py

html_docs: git_timeline
	@rm -rf ${SOURCEDIR}/_apidoc
	# @make apidoc
	@rm -rf ${BUILDDIR}/html ${BUILDDIR}/doctrees
	@rm -rf ${SOURCEDIR}/_autosummary*
	@rm -rf ${SOURCEDIR}/_automodapi
	@make html
	@rm -rf casa-*.log ${SOURCEDIR}/casa-*log

# Incremental build: keeps doctrees and autosummary stubs — much faster for iterative dev.
# Run html_docs at least once first to generate stubs.
html_fast: git_timeline
	@make html
	@rm -rf casa-*.log ${SOURCEDIR}/casa-*log

latexpdf: git_timeline
	@$(SPHINXBUILD) -M latexpdf "$(SOURCEDIR)" "$(BUILDDIR)" $(SPHINXOPTS) $(O)

pdf_taskdocs: git_timeline
	@rm -rf ${BUILDDIR}/latex ${BUILDDIR}/doctrees
	@rm -rf ${SOURCEDIR}/_autosummary*
	@make latexpdf
	@rm -rf casa-*.log ${SOURCEDIR}/casa-*log
