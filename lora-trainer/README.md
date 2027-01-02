# LoRA Trainer

LoRA Trainer trains a LoRA of a person, a style, an object, an animal, a piece of clothing, a place or a pose from your own images on your PotionUI server, follows the run live, lets you pick the best checkpoint from its samples and exports it to the models of the server, ready to use in a generation. Install it from this catalogue:
```text
https://raw.githubusercontent.com/M4-S4/potionui-plugins/main/plugins.json
```

Version 0.4.1. It needs PotionUI 0.4.0 or 0.4.1 and a graphics card with 12 GB of memory.

1. In **Admin › Plugins**, click **Install from catalog**, paste the catalogue URL and click **Read catalog**.
2. Click **Install** next to **LoRA Trainer**, then **Install** in the window that asks to confirm. It arrives in the list, disabled.
3. Turn it on with its switch. **LoRA Trainer** appears in the sidebar at once, without a restart.

![The Results tab of LoRA Trainer in the dark theme, for Vostrak, a standing pose on one leg: the two finished trainings with the model of each at left, the score of each step, the checkpoints with their samples, and the file name, Test and Export in the bar at the bottom](https://raw.githubusercontent.com/M4-S4/potionui-plugins/main/lora-trainer/docs/screenshots/result-dark.webp)

## What it needs on the server

- **A graphics card.** Training was measured on a 12 GB card, of which about 10 000 MiB must be free when a run starts, with 24 GB of memory on the server. On a smaller card, part of the model waits in the memory of the server and each step takes longer; on a card of more than 16 GB, a run takes most of the card to compute less, so about 20 000 MiB must be free on a 24 GB card. These settings are computed from the size of the file and were not tried on real cards. A card too small for the file you choose is refused with the size it takes. On a server without such a card, the page says that training is not available and the Check refuses to launch. When less memory is free as a run starts, the run stops at once with a message and waits for you to resume it; nothing is trained on the processor.
- **A base model that can be trained**, with its text encoder and its VAE. Two were tried on a real card: the MOSS-Image Base model in int8 (or in bf16 on a larger card), or the FLUX.2 Klein 4B Base model in bf16 (`flux-2-klein-base-4b.safetensors`). Eight more families can be chosen: seven were tried on one person, Krea 2 in one run, see the limits below. The page picks the recommended text encoder and VAE by itself, and says which file is missing.
- **A language model with vision** that PotionUI lends you, to write the captions for you. Without one, you write them yourself.
- **A background removal model** (BiRefNet), only for an object, an animal or a piece of clothing, and optional: with it, the likeness score looks at the subject and not at the setting. The Remove background tool of PotionUI uses the same file and offers to download it.
- **Disk space**: a run of the default length writes about 3 GB (checkpoints, samples and caches). **Clean up** frees most of it once you have exported.

Training opens only on the PotionUI versions it was tested on, 0.4.0 and 0.4.1 for this version. On another version the page says so; an admin can allow training anyway in the settings, at their own risk.

## Who can train

Every signed-in user sees **LoRA Trainer** in the sidebar, but only admins can train by default. In **Admin › Plugins › LoRA Trainer › Settings**, an admin can name a group whose members may train too. Each user sees only their own datasets and runs; admins see all of them.

## Using it

1. **New dataset.** The page is laid out like Generate: the **Dataset** and **Model** menus at the top, then the **Images**, **Training** and **Results** tabs, the settings at left, the images in the middle and the actions in the bar at the bottom. Open the **Dataset** menu and click **New dataset**. Choose a type (**Character**, **Style**, **Object**, **Animal**, **Clothing**, **Place** or **Pose**), give it a name, a trigger word (a made-up word such as `kzeya` that will call the subject in a prompt) and a class word (`woman`, `chair`, `cat`...), and tick the consent: for a person, that they agreed to have a LoRA trained on their likeness. Add 10 images or more of the subject, 15 or more for a better likeness: from your Library, your History or your Kits, or with **Upload**. The name, the type and the words can be changed later at left; the menu also searches, renames and deletes your datasets.

   ![The Dataset menu open over the images of Lumi, a fictional witch: a search field, five datasets grouped by type with their images and results, and New dataset](https://raw.githubusercontent.com/M4-S4/potionui-plugins/main/lora-trainer/docs/screenshots/home-dark.webp)
2. **Captions.** Each image needs a caption that describes what changes from one image to the next, such as the pose, the framing, the setting and the light, never what the LoRA must learn, such as the face of a person, the coat of an animal or the cut of a dress. **Write captions automatically** asks the language model for them; click an image to edit its caption at left, and give an image up to three caption variants, of which training picks one at random at each step. Training puts the trigger and class words at the start of every caption by itself, so they are never written into the captions.

   ![The Images tab of Qelvane, an invented room: the name, the type, the words and the caption type at left, the images with their captions beside](https://raw.githubusercontent.com/M4-S4/potionui-plugins/main/lora-trainer/docs/screenshots/dataset-dark.webp)
3. **Train.** Choose the base model in the **Model** menu, which groups the models by family with the size of each file; the times on the page depend on it. The text encoder and the VAE are picked for you, and **Swap** changes them. In the **Training** tab, say what you want: **Quick try**, to see if the images work before a full training; **Recommended**, the default; or **Trigger word only**, which takes about 2.3 times as long to train but keeps the person out of images that do not use the trigger word. The bar at the bottom shows the total time, the memory the run needs and **Launch**. The settings below the cards are optional: **Steps and sizes**, **Sample images**, **Expert settings**, and **Time and memory** for the detail of the estimate.

   **Launch** checks every image first: too few images, missing captions, images too small, blurry or nearly the same as another, captions that repeat each other, captions that rate the image or describe a permanent trait of the person, no face or several faces found for a person, a subject too small in the image for an object, an animal or a piece of clothing, the same person on most images for a piece of clothing or a pose, images that look alike for a pose, and whether the server has the disk space and a graphics card. If nothing is found, the run starts at once. A blocking finding keeps it from starting; after a warning, **Launch anyway** goes on. Each finding shows its image, with buttons to exclude it from the run or remove it from the dataset. Under **Sample images**, write up to four prompts of your own and choose one to four images per prompt; the time follows. **Sample quality** sets how the samples are drawn: **Faithful**, 50 steps, or **Fast**, 25 steps, which takes about half the time for each sample, with less detail; choose the checkpoint to export on Faithful samples.

   ![The Training tab of Korzuvia, an outfit: the text encoder and the VAE, the presets with the time of each and the advanced settings at left, the images to train on, and Launch in the bar with the time and the memory](https://raw.githubusercontent.com/M4-S4/potionui-plugins/main/lora-trainer/docs/screenshots/check-dark.webp)

4. **Follow the run.** The portrait takes shape from the samples drawn every 300 steps, each one fading into the next; **Replay** plays them again from the start. Beside it, a curve follows the likeness of the samples and the image being learned lights up among those of the dataset. The screen also shows the stages, the time left, the loss curve and the images that learn slowly. **Draw samples now**, **Save a checkpoint now** and the periods of checkpoints and samples work during the run. **Stop** saves a checkpoint at the current step and **Resume** continues from it; **Finish here** ends the training there instead, to choose and export one of the checkpoints it has.

   ![The training screen of Zyvrel, an invented creature, once the run has ended: the portrait with the samples of steps 0, 300, 600 and 900, the likeness curve, the images learned, and the settings, stages and journal of the run at left](https://raw.githubusercontent.com/M4-S4/potionui-plugins/main/lora-trainer/docs/screenshots/run-dark.webp)

5. **Choose and export.** When training ends, the run appears in the **Results** tab, which lists your finished trainings at left with the model each was trained on. The picked one shows its checkpoints with all their samples, a likeness score and its margin of error, plus a **Merged** row that averages the last three checkpoints; the likeness bars show one bar per checkpoint (click one to pick it). Click a sample to see it full screen and zoom in on a detail: the up and down arrow keys show the same sample at the other checkpoints, with the zoom on the same spot, and **Choose this checkpoint** picks the one on screen. **Refine +8** on a row draws 8 more images of that checkpoint to narrow the margin. Tick **select** on two rows or more and click **Merge N steps** to average your own choice; **Draw samples** draws the samples of a merged checkpoint and scores it. Pick one, name the file in the bar at the bottom and click **Export**: the LoRA is added to the models of the server with its trigger word. You can export another checkpoint afterwards, the merged one included, to compare them. **Test** starts a generation with the exported file and shows its image (**Export and test** exports the picked checkpoint first); **Delete** on a row deletes that checkpoint alone, and **Delete N steps** the selected ones; their samples and scores stay. **Clean up** deletes the checkpoints that were not exported last and the caches. **Film** makes a short video of a sample from the first step to the last, to download.

On a 12 GB card, the 900 steps of a default Character run take about 30 minutes at the speed of our tests (an estimated 1 h 10 with **Trigger word only**), and its samples add about 20 minutes. With **Trigger word only**, their default on MOSS-Image, a Style run of 20 images takes 1500 steps, about 1 h 50, and an Object run of 15 images 1200 steps, about 1 h 30, samples not counted. Without a C compiler on the server the 900 steps take an estimated 45 minutes; see [Speed](docs/reference.md#speed).

## Training and generations

One run trains at a time; the others wait in the queue. By default a generation goes first: when someone starts a generation during a run, the run saves a checkpoint and pauses, the generation goes through, and the run resumes from that checkpoint by itself once the server has been free of generations for 30 seconds. With **Protected run**, generations wait until the run ends instead.

Every setting, finding, state and limit is in the [reference](docs/reference.md), which PotionUI also shows in **Admin › Documentation** as "LoRA Trainer: reference".

## Limits worth knowing

- Seven types: a person (Character), a style, an object, an animal or invented creature, a piece of clothing or an accessory, a place, and a pose or action. Character was measured on MOSS-Image and, with one run on one person, on FLUX.2 Klein 4B. Style and Object follow common practice, Animal takes the settings of Character, Clothing and Pose those of Object, Place those of Style. Every type but Character was tried on MOSS-Image, on one invented subject each: a style, an object, a creature, an outfit, a room and a pose. A LoRA of a piece of clothing or a pose can also learn the people of the images: use images of several people.
- Without **Trigger word only**, a LoRA of a style, an object, an animal, an outfit, a place or a pose also shows it in images that do not use its trigger word. For these six types it is on by default with MOSS-Image only; it was not tried on them with another model, where you have to choose it yourself.
- FLUX.2 Klein 4B trains from its bf16 base model only. MOSS-Image trains from its int8 base model, or from its bf16 one with memory settings that were computed, not measured.
- Anima, Z-Image, FLUX 3 Image Klein, SDXL, Qwen-Image 2.1, Ideogram 4.6 and MiniMax H3-Image were tried on one person only, on a 12 GB card: each learned the face, and their settings may need changes. Ideogram 4.6 missed the hair colour with a noise setting corrected in 0.4.0, and gives it since. Krea 2 had one run of 900 steps on one person, which learned the face too. The [reference](docs/reference.md) gives the scores and lists what was never tried; the page itself no longer does.
- With a 12 GB card, Qwen-Image 2.1, Krea 2, Ideogram 4.6 and MiniMax H3-Image keep part of the model in the memory of the server, which makes each step slower.
- MiniMax H3-Image also needs its training LoRA file on the server, and about 64 GB of memory with a 12 GB card. The [reference](docs/reference.md) names the file.
- A LoRA of FLUX.2 Klein 4B is trained on the Base model and used with the distilled one, `flux-2-klein-4b.safetensors`, which the Flux2 preset runs. **Test** needs that file on the server.
- A dataset holds 200 images at most, PNG, JPEG or WebP, of at least 64 pixels on each side.
- For a person, the likeness score and the face check need a face detector and a face embedder among the models of the server; without them the samples show no score and you choose by eye.
- The exported LoRA has no base model tag: set it by hand in the model library, or the app warns at each generation.
- A generation that starts while samples are being drawn pauses the run for a moment; the samples of that step can stay incomplete.
- Not tried in this version: Windows without Docker, Linux without Docker, and macOS, which has no graphics card that training can use.

## Changes

### What changes in the next version

- **MiniMax H3-Image at 2048 pixels.** Resolution and Sample size offer 2048 for this model, the size it is made for, and the memory shown follows the size you choose. One run of 900 steps on a 12 GB card, on one person, took 3 h 20 and did not show a better likeness, so 1024 stays the default. See the [reference](docs/reference.md#limits).
- **A check on the words of your captions.** The check before a training now warns about words that rate the image, such as photorealistic or 8k, and, for a Character, about permanent traits such as freckles, a scar or the color of the eyes. It reads the captions you type too, shows the caption to correct, and never blocks the training. See the [reference](docs/reference.md#the-check).
- **Delete a checkpoint.** In the Results tab, **Delete** on a row frees the disk space of that checkpoint, and **Delete N steps** does it for the rows you select. The page first says how much it frees and what you lose. The samples, the scores and the exported files stay.
- **No more notes about what was not tried.** The Training tab no longer warns that a model or a setting was little tried. What was measured, and what was not, is in the [reference](docs/reference.md#what-was-never-tried).

### What changed in 0.4.1

- **A place stays behind its trigger word.** On MOSS-Image a Place now trains with **Trigger word only** by default, as Animal, Clothing and Pose do. Tried on one room: 7 of 8 control images show it instead of 5, and none of the four images without its trigger word instead of all four. The number of lamps is still often wrong. A run then takes about 2 h 18 instead of 1 h 15 on a 12 GB card.
- **A style and an object stay behind their trigger word.** On MOSS-Image, Style and Object now train with **Trigger word only** by default too, so every type but Character does. Tried on one invented style and one invented object: all 8 control images of each still show it, and none of the four images without its trigger word instead of all four. It no longer takes over other styles or other objects either. The object still ignores part of what is asked: its setting or action was followed in 4 of 8 images, with or without the option. On a 12 GB card a Style run then takes about 2 h 17 instead of 1 h 15, and an Object run about 1 h 53 instead of 1 h 03.
- **Captions of a style.** The language model is now also asked to leave out the patterns, the lines and the frame of the style: in the trial it named them in 19 captions of 20, which keeps the LoRA from learning them. With the new instruction, one caption of the same 20 images still named it. The language model still got the subject wrong on 5 images that are hard to read, so read the captions before you train.
- **Faster samples for Qwen-Image 2.1.** Its samples and its load test are now drawn without guidance, as its authors advise. On one LoRA of one person, a Faithful sample took 91 seconds instead of 152 on a 12 GB card, and the likeness was no lower.
- **Weight averaging.** A new experimental setting, off by default: every checkpoint, sample and export then uses the average of the last steps instead of the weights of one step. In one Qwen-Image 2.1 run on one person it changed the likeness by 0.01, within the margin of error.

### What changed in 0.4.0

- **A page laid out like Generate.** The **Dataset** and **Model** menus are at the top, followed on the same line by **Images**, **Training** and **Results**, the settings at left, the images across the width of the screen and the actions in a bar at the bottom. **Images** holds the images with their captions, **Training** the settings and the run in progress, **Results** the finished trainings and the other runs; what you chose in Training stays while you look at another tab. The Dataset menu replaces the first page: it searches your datasets, opens, renames or deletes one and creates a new one. The Model menu groups the models by family with the size of each file, and the text encoder and the VAE show theirs too. Clicking an image opens its caption at left.
- **Animals.** A fourth type, for one animal or one invented creature, with its own caption instructions and sample prompts. Tried on one invented creature with MOSS-Image: 7 of 8 control images show it. On that model an Animal trains with **Trigger word only** by default: without it the creature came back in every image that did not use its trigger word, with it in none of four. A run then takes about 1 h 26 instead of 49 minutes on a 12 GB card.
- **Clothing.** A type for one outfit or one accessory, with its own caption instructions and sample prompts. Tried on one outfit with MOSS-Image: 8 of 8 control images show it, on other people and on a mannequin. On that model Clothing also trains with **Trigger word only** by default: without it the outfit came back in every image that did not use its trigger word, with it in none of four. A run then takes about 1 h 52 instead of 1 h 02 on a 12 GB card.
- **Poses.** A type for one pose, gesture or action, with its own caption instructions and sample prompts. Tried on one pose with MOSS-Image: 8 of 8 control images show it. On that model a Pose also trains with **Trigger word only** by default: without it the pose came back in 3 of 4 images that did not use its trigger word, with it in none of four. A run then takes about 1 h 52 instead of 1 h 04 on a 12 GB card.
- **Places.** A type for one room, street or landscape, with its own caption instructions and sample prompts. Tried on one room with MOSS-Image, without Trigger word only: 5 of 8 control images show it, most of the others with too many lamps, and it came back in every image that did not use its trigger word. This is not corrected in this version.
- **The people of the dataset, looked for in the samples.** For a piece of clothing or a pose, the Results tab says how much the faces of the samples look like those of the dataset, next to the value before training. The Check warns when one person is on most images, and an experimental setting lowers the weight of the faces in the training.
- **A provisional score for a pose.** A language model that sees images says, for each sample, if it shows the pose of the dataset. The score is the share of yes: an estimate, to check by eye.
- **A score on the subject alone.** For an object, an animal or a piece of clothing, the likeness score cuts the subject out of its background before it compares, so a copied setting no longer raises it. The Check warns when the subject is too small in an image. Both need a background removal model on the server.
- **The model of each finished training.** The Results tab names the family, the file and the size of the model a LoRA was trained on.
- **Your own sample images.** Write up to four prompts and draw one to four images for each, and see the time they add before you launch.
- **The type of a dataset can be changed.** It can be switched after the dataset was created; the page asks to confirm the consent again when the new type needs another one, and marks the captions written for the former type, to write again or keep.
- **A portrait that takes shape.** A run in progress shows its samples fading into each other, one after the other, a curve of their likeness, and the image of the dataset being learned at that step. No extra image is drawn for it. The likeness is computed on the processor after each round of samples, and only where the server can do it there.
- **A film of the training.** A finished run can make a short video of a sample from the first step to the last.
- **Presets that follow your dataset.** The recommended steps now depend on what you train, on the model and on the number of images, and the card says when they were changed for your images. Style and Object take alpha 16, a second training size of 768 pixels and 5 % of steps without the caption, like Character, instead of 1800 steps with alpha 1. The alpha follows the rank. Only Character with 17 images was measured; the rest follows common practice, see the [reference](docs/reference.md#what-the-presets-adapt-to).
- **Simpler training settings.** Choose the base model, then one of three presets, **Quick try**, **Recommended** or **Trigger word only**, each with its time for that model. One **Launch** button checks the images and starts the run. The other settings are folded in three groups and can be opened before any check.
- **Time and memory before you launch.** The page gives the total time, the hour the run should be ready, and the memory needed against that of the card. The times come from the last runs of your server once it has some, and from our tests until then; on another graphics card they are an estimate, shown as a range and marked as such.
- **Progress from every tab.** A run in progress stays at the top of the page with its step, whatever the dataset you look at; click it to open it.
- **FLUX.2 Klein 4B.** The Training tab takes a second base model: choose its Base file and the run is set for it. A Character run defaults to 1200 steps with it, which take about 30 minutes at the speed of our tests on a 12 GB card, Fast samples included. In our test the likeness in PotionUI rose from 0.17 without the LoRA to 0.57 with it, on one person.
- **Eight more model families.** Anima, Z-Image, FLUX 3 Image Klein, Qwen-Image 2.1, Krea 2, Ideogram 4.6, SDXL and MiniMax H3-Image can be chosen as base model. Each was trained on a 12 GB card, so the page gives its time and its memory. A step at 1024 pixels takes from half a second with SDXL to 8 seconds with Krea 2. In one run each on one person, the likeness score went from between 0.01 and 0.28 before training to between 0.56 and 0.68 at step 900. That of Krea 2 was not measured.
- **Captions as tags or as JSON.** Beside its prose caption, an image can keep a caption in the style the family you train on reads.
- **Other graphics cards.** The memory settings of a run now follow the size of the card: a smaller card keeps part of the model in the memory of the server, a larger one can take the bf16 base model of MOSS-Image. Only the 12 GB settings were measured.
- **Faster steps on cards of more than 16 GB.** A run keeps as much of its intermediate results on the card as fits instead of computing them twice, compiles the blocks of every model family that fits whole, and writes the captions on the card. The training computes the same thing, so the steps and the rate stay the same. The gain is computed, not measured: at most a third of a step, reached on a 24 GB card with SDXL and Anima and on an 80 GB card with most others. If the card runs out of memory during a step, the run redoes that step without keeping anything and goes on. The time shown also knows the RTX PRO, A40, L40S, A100, H100 and H200 cards.
- **Add steps.** A finished run can train further from where it stopped, from the Results tab, without starting over.
- **Start from.** A new run can start from a LoRA you already trained instead of the base model alone, on the same dataset or another one. The effect on quality was not measured.
- **Faces found on large photos.** The check no longer reports several faces on a photo of one person because the photo is large. The face boxes and the likeness score of a run use the same reduced copy, so they rest on the real face.
- **Models kept partly in the memory of the server.** A run on Qwen-Image 2.1, Ideogram 4.6 or MiniMax H3-Image with a card too small for the whole model no longer stops at its first step.
- **Captions typed quickly.** A caption you type while another change of the same image is being saved is no longer erased.
- **Model list that fails to load.** The Training tab now offers to try again, and picks the recommended text encoder and VAE as soon as the list is read. They used to stay empty.

### What changed in 0.3.1

- **Shorter steps for Character runs.** A Character run now also trains each image at 768 pixels beside 1024, and trains 5 % of its steps without the caption. A step took about 1.9 seconds on average instead of 2.5 on a 12 GB card, so the 900 steps take about 30 minutes instead of 40. Over two runs with different seeds the likeness score was 0.64, as before, and the likeness of other people 0.43 instead of 0.45. Measured on one person. Both stay adjustable in New run.
- **Caption dropout.** New run has a field for the share of the steps trained without the caption, and **Also train at** now sits with the main options.
- **Training time.** The time shown before a launch follows the sizes the run trains at.

### What changed in 0.3.0

- **PotionUI 0.4.1.** Training opens on it as on 0.4.0.
- **Faster training.** On a 12 GB card a step takes about 2.6 seconds instead of 5, so 1800 steps take about 1 h 20 instead of 2 h 30, before the time of the samples. The likeness score was 0.62 instead of 0.65 in the test, on one person. It needs the C compiler that the current Docker image of PotionUI installs; without it a step takes about 4 seconds.
- **Shorter Character runs.** A Character run now defaults to 900 steps and alpha 16 instead of 1800 steps and alpha 1, which halves its time. The likeness score was 0.64 instead of 0.62 in the test, on one person; the likeness of other people rose from 0.41 to 0.45, within the limit set before the test. Both stay adjustable in New run.
- **Only with the trigger word.** New run offers a second kind of training that keeps the person out of images that do not use the trigger word. It takes about 2.3 times as long. Measured on one person.
- **Finish here.** A stopped run no longer has to be resumed to the end: choose and export one of the checkpoints it already has.
- **More warnings in the Check.** It warns when two captions are nearly the same, when the captions of the dataset repeat each other, and when an image of a person shows several faces.
- **Style and Object recipes.** Not measured on a real run yet: they keep 1800 steps and alpha 1.
- **Start later, limits and assistant.** A run can wait for a time or for a free graphics card, an admin can limit the training disk and hours per plan, and the assistant or an MCP client can read your runs, plan one and start it with your approval.
- **Experimental options.** Six quality options and the LoKr adapter, all off by default. Only the anchor and the preservation were measured, on one person.

### What changed in 0.2.0

- **Turbo samples.** A new sample profile draws each sample in 8 steps with a small speed LoRA made for the base model, added only while the samples are drawn. In a full run on a 12 GB card a sample took about 31 seconds instead of about 150, and the run ended 28 minutes sooner with the same best checkpoint. New run offers it once an administrator has added that file to the models; Faithful stays the default.
- **Sample size.** Samples can be drawn at 512 or 768 px instead of the training size, about twice as fast at 768.
- **Samples before training.** A checkbox, on by default, draws the samples of the base model before the first step.
- **Lower memory peak.** The samples are decoded on the processor on a 12 GB card, which keeps the peak under the training one.

### What changed in 0.1.1

- **Captions written faster.** On a 12 GB card the text encoder now writes the captions on the graphics card when at least 9 200 MiB are free, in under a second a caption instead of about 25 seconds on the processor.
- **Windows without Docker.** A process left by a forced stop is stopped again at the next stop of the same run.
- **Measured times in the docs.** Samples take about 150 seconds an image with the Faithful profile and about 75 with Fast; choose the checkpoint on Faithful samples. A generation waits for a protected run to end.

### What changed in 0.1.0

- **First version.** Datasets of a person with captions written by a language model, a Check before each run, live follow of the run with samples and loss curve, commands during the run, a result screen with likeness scores, their margin of error and a button to refine them, a merge of the last checkpoints or of the steps you tick and samples drawn for a merge, export to the models of the server, test generation and clean up.

## License

GPL-3.0, like the other plugins of this repository; the text is in the [LICENSE](https://github.com/M4-S4/potionui-plugins/blob/main/LICENSE) of the repository.
