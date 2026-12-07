# C.O.M. - Customized Order Management

Turn a dish photo or description into a polished menu listing, then let customers customize it with taste preferences, cooking instructions, dietary needs, and allergy alerts. The flow generates a clear, icon-coded kitchen ticket with preview images showing cooks exactly which ingredients to add or remove.

This is an AWS version of a PartyRock app. A static website calls a small REST API. Each AI widget is one Lambda function that calls Amazon Bedrock.

**Status:** code and infrastructure are written. Nothing is deployed yet.

## How it works

1. **Step 1, Create Menu Listing.** Upload a dish photo (optional). The AI names the dish and lists its ingredients. A Correction box overrides mistakes. The AI then writes the menu listing.
2. **Step 2, Customize Order.** Set salt, sugar, and spice levels, a special request, extra cooking time, dietary preferences, and up to three allergies plus a free-text allergy note.
3. **Step 3, Order Summary.** Pick a language (English, Mandarin, or Malay). The AI writes the kitchen ticket. Two preview widgets describe the ingredients to add and to remove.

Widgets depend on each other, so **Run All** runs them in order: Detected Dish, Menu Listing, Order Summary, then the two previews together. Every output box also has its own Run button.

## Widgets

| PartyRock widget | Type | Uses |
|---|---|---|
| Upload Dish Photo | User input (file, optional) | none |
| Detected Dish Name and Ingredients | AI text | Upload Dish Photo, Correction |
| Correction | User input (text, optional) | none |
| Menu Listing | AI text | Detected Dish Name and Ingredients, Correction |
| Salt Level, Sugar Level, Spice Level | User input (slider: None, Low, Medium, High, Extra) | none |
| Customer Special Request | User input (text, optional) | none |
| Additional Cooking Time, Dietary Preferences | User input (dropdown) | none |
| Allergy Option 1, 2, 3 | User input (dropdown) | none |
| Other Additional Allergy | User input (text, optional) | none |
| Order Summary Language | User input (dropdown) | none |
| Customized Order Summary | AI text | Menu Listing, all Customize Order inputs, Order Summary Language |
| Added Ingredients Preview | One real photo per added ingredient (drawing if none found) | Customized Order Summary, Customer Special Request |
| Removed Ingredients Preview | One real photo per removed or reduced ingredient, each with a red X (drawing if none found) | Customized Order Summary, Customer Special Request |
| Menu Listing pictures (added) | One real photo per meal in the listing (drawing if none found) | Menu Listing |

**About the pictures.** No Bedrock image model can be used from this account: Nova Canvas and Titan Image reached end of life on 2026-09-30, and the Stability models are Legacy and refuse accounts that have not used them recently. So the pictures are **real photos found on Wikimedia Commons, not images generated for this order**:

1. The Claude model reads the order (or the menu listing) and lists exactly which ingredients were added or removed (or which meals are listed), with a plain search name for each.
2. For each item, in parallel, the Lambda searches Wikimedia Commons for photos with a free license (CC BY, CC BY-SA, CC0 or public domain). Claude looks at the file names and descriptions and picks the photo that shows the item, so the result is a photo of the same food, not of this exact plate.
3. The photo is downloaded by the Lambda (only from `commons.wikimedia.org`, `upload.wikimedia.org` and `thumb.wikimedia.org`, over https, no redirects, size limited, JPEG checked) and sent to the page. The page never contacts Wikimedia itself.
4. Every photo shows a credit (author, license) that links to its Commons file page. Please keep it: the CC BY licenses require it.
5. On removed ingredients the page draws the red X over the picture.
6. If no photo is found for an item (for example a rare dish such as Wat Tan Hor may only match a similar dish), the Claude model draws a small illustration instead. The page labels it "Illustration (no photo found)". The drawing is cleaned against an allow-list of shapes and attributes first.

Photos are only as good as what Commons has. A dish with no photo gets the closest match or a drawing. Use an item's own Run button to try again.

If a photo-quality image model becomes available to the account, only the Lambdas in `backend/menu_image`, `backend/added_ingredients_preview` and `backend/removed_ingredients_preview` need to change.

## Files

| File | Purpose |
|---|---|
| `frontend/index.html` | The whole web page (HTML, CSS, JS inline). Renders AI text with marked and DOMPurify. |
| `frontend/config.js` | `window.APP_CONFIG = { apiUrl, apiKey }`. Empty placeholder, generated at deploy time, ignored by git. |
| `backend/detected_dish/app.py` | Lambda for Detected Dish Name and Ingredients (`POST /detected-dish`) |
| `backend/menu_listing/app.py` | Lambda for Menu Listing (`POST /menu-listing`) |
| `backend/menu_image/app.py` | Lambda that draws one picture per meal in the listing (`POST /menu-image`) |
| `backend/order_summary/app.py` | Lambda for Customized Order Summary (`POST /order-summary`) |
| `backend/added_ingredients_preview/app.py` | Lambda for Added Ingredients Preview (`POST /added-ingredients-preview`) |
| `backend/removed_ingredients_preview/app.py` | Lambda for Removed Ingredients Preview (`POST /removed-ingredients-preview`) |
| `infra/template.yaml` | AWS SAM template: API Gateway, Lambdas, log groups, IAM, S3, CloudFront |
| `.kiro/steering/project.md` | Project rules every Kiro chat follows |
| `PartyRock-COM/` | Source screenshots and `Widget.txt` from the PartyRock app |

## Design notes

- Each Lambda is one Python 3.13 file that uses only the standard library and boto3 (already in the Lambda runtime). There is no `requirements.txt`, so deploying needs no local Python or Docker.
- Lambdas call Bedrock `converse` with the widget prompt as the system prompt, `maxTokens` 1024, and no `temperature` or `topP`. Inputs over 4000 characters are rejected with HTTP 400.
- The API key and usage plan (2 requests per second, burst 5, 1000 per day) limit use and spend. They are **not** authentication. Anyone who opens the website can read the key.
- CORS allows only the CloudFront site. The website bucket is private and reachable only through CloudFront.
- The Bedrock permission is `bedrock:InvokeModel` on three exact ARNs for the chosen model. There are no wildcards.
- CloudFront caches files for up to 24 hours. After uploading a new `index.html` or `config.js`, invalidate the cache using the `DistributionId` output.
- Before deleting the stack, empty the website bucket, because CloudFormation cannot delete a bucket that still holds files.
- Lambda logs keep error details and, for the pictures, the short ingredient or dish names used as photo search terms. They never keep the order text, special requests or uploaded files. Logs are kept for 14 days.
- The photo lookups send only those short search terms (for example "prawn") and a User-Agent naming this app to Wikimedia Commons. Nothing else about the customer or the order leaves AWS.
