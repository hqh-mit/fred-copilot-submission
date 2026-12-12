# Where this folder comes from

This is the stock FrED app from [mit-fredfactory/fred-device](https://github.com/mit-fredfactory/fred-device), copied at commit `94f8520` ("Fixed based on working fred"). That is the version already installed on the FrED Pis. The upstream repo has no license file. Its code is MIT FrED Factory's, used here for the 2.sFrED class project.

Team changes to the app go in this folder through pull requests. To see what we changed from stock:

```bash
git diff <first commit> -- fred-device/
```

**Safety:** `main.py` starts the fan (50%) and the spool motor as soon as it launches, and the stock code has no over-temperature cutoff. Any change here needs a teammate's review (see `.github/CODEOWNERS`). Test it with someone at the machine, and the first time with the 12 V supply unplugged.
