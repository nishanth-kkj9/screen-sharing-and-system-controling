---
description: Run the full test suite and report the Network Stack Dashboard status honestly
---
Stop any running Host (port 5000 is used by the suite). Run `.\.venv\Scripts\python.exe -m unittest discover -s tests` and report the last lines of output, the number of tests and the number skipped.

Then open the Host and Viewer dashboards on this laptop (Menu > Network Stack Dashboard), press "Copy this computer" on each, and list every metric whose status is not "available" with its reason. Do not describe any value you did not see. Items that need a second computer must be listed as not tested.
