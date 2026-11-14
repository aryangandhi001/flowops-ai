# LLM call trace: measured

_Generated 2026-11-13 18:50 UTC by `experiments/llm_trace/trace_calls.py`; model `qwen2.5:3b` via Ollama, local. Rows were read back from PostgreSQL, then the transaction was rolled back._

## A. understand, normal path

Request: `Bhai ORD-1005 ka scanner toot gaya, replacement chahiye jaldi`

Source of the final answer: **llm**

Parsed: intent `support.delivery_issue`, orders ['ORD-1005'], invoices [], preference `replacement`, category `damaged_item`.

| id | purpose | prompt_version | attempt | status | input_tokens | output_tokens | latency_ms | cost_usd | request_hash | error_detail | output_json |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `5` | `understand` | `understand-v1` | `1` | `ok` | `660` | `51` | `821` | `0.000000` | `cf9491af8ae2…` |  | `{"intent": "support.delivery_issue", "category": "damaged_item", "confidence": "medium", "preference": "replacement", "order_numbers": ["ORD-1005"]}` |

## B. understand, garbage injected on attempt 1, repaired by the model

Request: `Customer wants a refund on INV-1001`

Source of the final answer: **llm**

Parsed: intent `support.refund_request`, orders [], invoices ['INV-1001'], preference `None`, category `refund_request`.

| id | purpose | prompt_version | attempt | status | input_tokens | output_tokens | latency_ms | cost_usd | request_hash | error_detail | output_json |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `6` | `understand` | `understand-v1` | `1` | `invalid_output` | `0` | `0` | `0` | `0.000000` | `e00af0cf69b0…` | `output is not JSON` |  |
| `7` | `understand` | `understand-v1` | `2` | `ok` | `701` | `42` | `684` | `0.000000` | `57eb74989f15…` |  | `{"intent": "support.refund_request", "confidence": "high", "invoice_numbers": ["INV-1001"]}` |

## C. disambiguate between two invoices

Request: `The payment of 14,160 last week was for the printer invoice, not the licences`

Source of the final answer: **llm**

Chosen: `INV-1001`; reason: The payment of 14,160 last week was for the printer invoice (INV-1001), as indicated by the fact 'items': 'thermal receipt printer' and the total amount '14160.00' which matches the payment.

| id | purpose | prompt_version | attempt | status | input_tokens | output_tokens | latency_ms | cost_usd | request_hash | error_detail | output_json |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `8` | `disambiguate` | `disambiguate-v1` | `1` | `ok` | `257` | `75` | `1136` | `0.000000` | `68999777cd32…` |  | `{"reason": "The payment of 14,160 last week was for the printer invoice (INV-1001), as indicated by the fact 'items': 'thermal receipt printer' and the total amount '14160.00' which matches the payment.", "choice_id": "INV-1001"}` |

## Request body sent for C (messages abridged)

```json
{
  "model": "qwen2.5:3b",
  "messages": "[system, user]",
  "temperature": 0.0,
  "max_tokens": 200,
  "response_format": {
    "type": "json_schema",
    "json_schema": {
      "name": "disambiguate",
      "schema": {
        "additionalProperties": false,
        "description": "``disambiguate``: one candidate id, or null for \"cannot tell\".",
        "properties": {
          "choice_id": {
            "anyOf": [
              {
                "type": "string",
                "enum": [
                  "INV-1001",
                  "INV-1002"
                ]
              },
              {
                "type": "null"
              }
            ],
            "title": "Choice Id"
          },
          "reason": {
            "title": "Reason",
            "type": "string"
          }
        },
        "required": [
          "choice_id",
          "reason"
        ],
        "title": "Choice",
        "type": "object"
      }
    }
  }
}
```
