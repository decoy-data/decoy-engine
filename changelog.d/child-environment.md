### Security (an isolated run hands over the credentials that its job needs, CHILD-ENVIRONMENT, 2026-12-29)

- The child process of `run_pipeline_isolated` and of the memory probe gets a fixed list of environment
  variables: those of Python, the system libraries, the temporary folder, the locale and the engine.
  Before, it got a copy of all variables of the parent.
- It gets a credential in four cases only: the variable that `mask_secret_ref: env:NAME` names, the
  variable that `credentials_ref: env:NAME` of a source names, `DECOY_PACK_SIGNING_KEY` when the
  post-scan uses the `classifier` detector, and the sign-in variables of a cloud source. An S3 source
  adds `AWS_*` and `BOTO_CONFIG`. A Google Cloud Storage source adds the variables that the Google
  client reads, `NETRC` among them. Both add the proxy and certificate settings, and a proxy address can hold a password.
- The type of a target adds nothing. The child still reads the whole job configuration.
