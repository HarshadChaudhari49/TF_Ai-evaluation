"""Integration adapter connecting the standalone ingestion_agent (submission
acquisition, PDF conversion/validation) to the existing tf_eval evaluation
engine (rubrics, Gemini calls, scoring). Neither side imports this package;
it is the only thing that imports both.
"""
