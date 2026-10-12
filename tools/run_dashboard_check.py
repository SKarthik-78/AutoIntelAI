import runpy
import sys
import traceback

try:
    runpy.run_path('frontend/dashboard.py', run_name='__main__')
    print('Executed without raising an exception')
except SystemExit as e:
    print('Exited during execution (likely due to Streamlit stop/rerun):', e)
except Exception:
    print('Error during execution:')
    traceback.print_exc()
    sys.exit(1)
