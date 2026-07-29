terraform {
  required_version = ">= 1.0"
  required_providers {
    # Bounded at the next major so an upstream release cannot silently change
    # resource schemas under CI (as happened with azurerm 4 -> 5).
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.0, < 7.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = ">= 2.0, < 3.0"
    }
    null = {
      source  = "hashicorp/null"
      version = ">= 3.0, < 4.0"
    }
  }
}
