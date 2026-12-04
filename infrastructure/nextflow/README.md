# Nextflow (SPEC v1.2 addendum §4.2; SPEC §8 "PGx pipelines: Nextflow").
#
# Orchestrates the CPU genomics steps (WGS variant processing, star-allele
# calling) that the Python workers do not run. Profiles and process labels live
# in the root `nextflow.config`:
#
#   nextflow run <pipeline> -profile docker   # containerised executors
#   nextflow run <pipeline> -profile local    # local executors
#
# Process labels `cpu`, `highmem`, `gpu` map tasks to hardware per addendum §4.1
# (e.g. WGS variant processing -> highmem; star-allele calling -> cpu; GPU model
# training is handled by the Python environments, not Nextflow).
#
# Pipelines themselves are declared under `workflows/{scrna,pgx,
# pharmacovigilance,hcc_risk}` (SPEC §2.2) and land with their milestones.