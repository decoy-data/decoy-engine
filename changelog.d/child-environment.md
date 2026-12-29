### Security (an isolated run hands over no credentials, CHILD-ENVIRONMENT, 2026-12-29)

- The child process of `run_pipeline_isolated` and of the memory probe gets a fixed list of environment
  variables: those of Python, the system libraries, the temporary folder, the locale and the engine.
- A job adds the variable that `mask_secret_ref: env:NAME` names, and `DECOY_PACK_SIGNING_KEY` when its
  post-scan uses the `classifier` detector.
- A job with an S3 or a Google Cloud Storage source adds the variables of that client (`AWS_*`, or the
  Google sign-in and project names), the proxy and certificate settings, and the variable that an `env:`
  reference of the source names. All other credentials stay in the parent. A target adds nothing.
