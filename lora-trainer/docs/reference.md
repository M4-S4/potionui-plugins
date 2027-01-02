# LoRA Trainer: reference

Every setting, every option of a run, every finding of the Check, the states of a run, what an export writes and what Clean up deletes. The [README](https://github.com/M4-S4/potionui-plugins/blob/main/lora-trainer/README.md), also in Admin › Documentation as "LoRA Trainer", gives the short version.

## Admin settings

In **Admin › Plugins › LoRA Trainer › Settings**:

| Setting | Values |
|---|---|
| Group allowed to train | The identifier of a group whose members may train. Empty by default: only admins may train. |
| When a generation starts during a training run | **Generation first** (default): the run saves a checkpoint and pauses, the generation goes through, then the run resumes from that checkpoint. **Protected run**: generations wait until the run ends. |
| Longest training run | 24 hours by default, from 1 to 168. A run that reaches it stops and keeps its last checkpoint. Only the training steps count, not the time spent waiting or paused. |
| Wait before a paused run resumes | 30 seconds by default, from 5 to 600: how long the server must stay free of generations before a paused run takes the graphics card again. |
| Disk space for datasets and runs | 100 GB by default, from 1 to 10 000. A new run is refused once the datasets and runs of LoRA Trainer hold this much. |
| Train on a PotionUI version this plugin was not tested on | Off by default. Training opens only on the PotionUI versions each model family was tested on, 0.4.0 and 0.4.1 in this version. The families not tried on a graphics card yet were checked with tests on 0.4.0 only. On, training opens on any version, at your own risk: a run may fail or give a LoRA that does not load. |

### Limits per plan

The plugin adds two limits that an admin can put on a plan in **Admin › Plans**, like any other limit of the server. Both apply per user, on top of the settings above, and an admin the plan settings exempt is never refused.

| Limit | What counts |
|---|---|
| Disk space for training datasets and runs | The files of the user's datasets and runs. The shared training cache does not count. A new run is refused when its estimate would go over. |
| Training hours per month | The time the user's runs held the graphics card this month: preparing, caching, training and drawing samples. Time paused for a generation or waiting for a choice does not count. A new run is refused once the hours are spent, until the first day of next month. A run already going is not stopped. |

In the **Training** tab, an admin also sees the size of the training cache that runs share (the encoded captions and images) and a **Clear cache** button. Clearing it is refused while a run is active; the next run builds what it needs again.

## The page

| Part | What it holds |
|---|---|
| **Dataset** menu | Your datasets by type, with a search on the name, the type and the words, the number of images and results of each and what waits for an export. The button at the end of a row renames or deletes a dataset; **New dataset** creates one. |
| **Model** menu | The base models of the server by family, with the size of each file. A model this server cannot train on stays in the list with the reason. The page keeps the last model chosen for each dataset, in this browser. |
| **Images** tab | The settings of the dataset and its captions at left, its images beside. Clicking an image opens it at left with its caption. The boxes on the images select several of them, to include, exclude or remove them together. |
| **Training** tab | The files, the presets and the options at left, the images the run will train on beside. While a run of the dataset trains, it shows that run; **Set up another training** goes back to the settings. |
| **Results** tab | The finished trainings of the dataset at left, with the model of each, and the picked one beside. The runs that failed, were cancelled or were interrupted are under **Runs without a result**. |
| Bar at the bottom | The state of what is on the screen and its actions: **Launch** in Images and Training, the commands of a run, and the export in Results. |

The three tabs sit on the same line as the two menus, and under them on a narrow screen. A run in progress stays at the top right, whatever the dataset on the screen. The address of the page names the screen you are on, such as a tab of a dataset, a run or a result: reloading the page or opening that address again shows the same screen.

## Who can train

Every signed-in user sees **LoRA Trainer** in the sidebar. A user who may not train gets "You are not allowed to train on this server" on the page. A user who may train sees only their own datasets and runs; an admin sees those of every user. An API key needs the `content` scope to change datasets and runs, and the `generate` scope to act on a running run or start a test generation.

## Datasets

| Field | Rule |
|---|---|
| Name | 1 to 80 characters, unique among your datasets. |
| Type | Character (a person), Style, Object, Animal (one animal, or one invented creature), Clothing (one outfit or one accessory), Place (one room, street or landscape) or Pose (one pose, gesture or action). The type sets the instruction given to the language model that writes the captions, the sample prompts, the number of steps and how the likeness is scored. It can be changed later; when the new one needs another consent, the page asks for it, and the captions already written are marked, see [Captions](#captions). |
| Trigger word | 2 to 32 letters, digits, underscores or hyphens: the made-up word that calls the subject in a prompt. |
| Class word | One line of 1 to 40 characters that says what the subject is, such as `woman`, `chair`, `cat` or `dragon`. |
| Consent | A box to tick. Character: the person shown in the images agreed to have a LoRA trained on their likeness. The other types: you may use the images to train a LoRA on them. The page does not create a dataset without it. |
| Images | 200 at most, PNG, JPEG or WebP, from your Library, your History or your Kits, or uploaded from your computer into your Library. |
| Caption | 2000 characters at most, plus up to three variants of the same length. |

An image can be excluded from the next runs without being removed from the dataset. A dataset that a run uses cannot be deleted; each run trains on a frozen version of the dataset, so changing the dataset later does not change a run that was launched.

### Captions

**Write captions automatically** sends each image without a caption to a language model with vision that PotionUI lends you: your default model, or one an admin assigned to you. The model is asked for three captions of the image that describe what changes from one image to the next, never what the LoRA must learn, and without a name or a trigger word. For a Character, that is the pose, the framing, the clothing, the setting and the light, never the face nor any permanent feature; for a Style, the subjects, their pose, the setting and the framing, never the medium, the technique, the palette, the patterns, the lines nor the frame around the picture; for an Animal, its position, the framing, the setting and the light, never its coat, its colors, its markings or its breed; for Clothing, the person who wears it, the setting, the light, and the other clothes when the class word names a single garment or accessory, never its cut, its colors, its fabric, its pattern, its logo or its brand (when the class word names a whole outfit, such as a costume or a uniform, nothing the person wears is to be mentioned); for a Place, the viewpoint, the hour, the weather, the light and who is passing, never the architecture, the furniture, the materials or the colors; for a Pose, the person, the clothes, the setting, the camera angle and the light, never the position of the body nor the action. The first becomes the caption, the others its variants. **Cancel captioning** stops the job, and **Resume captioning** goes on with the images still without a caption.

Training puts the trigger word and the class word at the start of every caption by itself. At each step it picks one of the captions of the image at random, when the image has variants.

Each image can also keep one caption per style, beside its prose caption: `tags` (comma-separated tags) and `json` (a structured description). Every model family reads one style, and a run trains on the captions of that style; the Check and the frozen version of the dataset use them too. Anima reads tags, Ideogram 4.6 reads JSON, and the other families read prose. **Caption type**, in the Images tab, has a button per style: each shows, edits, counts and writes the captions of its own style, and **Write captions automatically** asks the language model for a caption in that style. Caption variants belong to the prose caption; a run on another style trains on its one caption. The findings on similar captions look at prose captions only, since tags repeat by nature.

When the type of a dataset changes, its captions stay but each one keeps in memory the type it was written for, since a caption written for a Character may describe what an Object must learn. The Images tab says how many are concerned, with **Write them again**, which replaces only those, and **Keep them**, which stops the reminder. Typing a caption anew, or going back to the first type, does the same.

## The Check

The Check runs when you click **Launch**, or **Only check** to look without starting. With no finding, the run starts at once. A blocking finding keeps it from starting. After a warning, the button becomes **Launch anyway**. The result of the last Check is kept in your browser and shown again while the dataset has not changed.

| Finding | Kind | When |
|---|---|---|
| Too few images | Blocking | Fewer than 10 active images. |
| Few images | Warning | Fewer than 15 active images. |
| No caption | Blocking | An active image has no caption. |
| Trigger word in a caption | Warning | A caption or variant already holds the trigger word, which training adds itself. |
| Quality words | Warning | A prose caption or variant rates the image instead of describing it, with words such as photorealistic, 8k, masterpiece, best quality or highly detailed. |
| Permanent trait described | Warning | Character only. A prose caption or variant describes what never changes on the person: freckles, a mole, a scar, dimples, the color of the eyes or of the skin, the shape of the nose, the eyes, the lips, the cheekbones or the jaw. |
| Image too small | Blocking | A side under 64 pixels. |
| Low resolution | Warning | An image with less than 9/10 of the area of the training size. It trains at a lower resolution, or is enlarged when **Upscale small images** is on. |
| Blurry image | Warning | The sharpness of the image (variance of the Laplacian) is under 100. |
| Near-duplicate images | Warning | Two images whose embeddings are 95 % alike or more. Needs an image embedder among the models of the server, else a warning says they were not looked for. |
| Similar captions | Warning | The caption of an image shares 80 % or more of its words with the caption of another image. The words count once each, without case, order or punctuation. |
| Captions that repeat each other | Warning | Half of the pairs of captions of the dataset share 50 % or more of their words. Looked for from 10 captions on. |
| No face | Warning | Character only. No face was found on the image. Needs a face detector among the models of the server, else a warning says faces were not looked for. |
| Several faces | Warning | Character only. More than one face was found on the image, people in the background included. Faces are looked for on a copy of the image reduced to 640 pixels on its long side, so a very small face in the background can be missed. A face the detector is less sure of, turned down for example, counts only when it is the only one of the image. |
| Small subject | Warning | Object, Animal and Clothing only. The subject fills less than 5 % of the image, once cut out of its background. A larger thing beside a small subject can be taken for it, and the warning then does not come. |
| No subject | Warning | Object, Animal and Clothing only. Nothing stands out from the background of the image. |
| Subjects not looked at | Warning | Object, Animal and Clothing only. The server has no background removal model, see [The background removal model](#the-background-removal-model). |
| Same person | Warning | Clothing and Pose only. The largest faces of more than half of the images look like one person: a cosine of 0.35 or more between their face vectors. On 214 public portraits, 97 % of the pairs of one person were over it and 1 pair of strangers in 20 000. Needs the face models of the server, else a warning says people were not compared. |
| Images that look alike | Warning | Pose only. Half of the pairs of images are 87 % alike or more as a whole, so the LoRA may learn their setting or framing with the pose. On public images, 20 sets of one pose or action with varied people and places stayed under 84 %, and images of a single scene were mostly over 88 %. |
| Captions of another type | Warning | Captions were written before the type of the dataset changed, and neither written again nor kept. |
| Unreadable image | Blocking | The image is missing or cannot be read. |
| Base model refused | Blocking | The chosen base model cannot be trained on, such as the distilled FLUX.2 Klein, or MiniMax H3-Image without its training LoRA. |
| Not enough disk space | Blocking | Less free disk than the run needs. |
| Over the disk quota | Blocking | The run would bring LoRA Trainer over its quota. |
| Over the disk of the plan | Blocking | The run would bring the user's datasets and runs over the disk limit of their plan. |
| Training hours spent | Blocking | The user has spent the training hours of their plan this month. |
| No graphics card | Blocking | The server has no graphics card that training can use. |
| Version not tested | Blocking | The PotionUI version is not one the model family was tested on, and the admin setting is off. |

Each finding on an image shows the image, with **Exclude** and **Remove**. A finding about a caption also shows the caption to edit, and a similar caption names the image it is close to.

Quality words and Permanent trait described look for a short list of English words in the captions, those you type by hand included. They miss other ways to say the same thing, and can report a word that has its place in the caption: nothing is changed for you, and the run can start anyway. Hair, makeup and tattoos are not reported. Captions in tags or in JSON are not read for these words. The effect of these words on a LoRA was not measured here.

The two findings on similar captions compare the main caption of each image, not its variants, and leave out captions of fewer than 6 different words. Their limits come from the captions of one dataset.

The free memory of the graphics card is not part of the Check: it changes from one minute to the next. It is read when the run leaves the queue. With less than about 10 000 MiB free, the run does not start: it becomes Interrupted with "The graphics card did not have enough free memory to start the run", and **Resume** puts it back in the queue once you have freed the card.

On a server without a graphics card that training can use, the page says "This server has no graphics card that training can use", and the Check blocks with the same words.

## Options of a run

The **Training** tab fills every option from the preset you choose. The options are folded in three groups, **Steps and sizes**, **Sample images** and **Expert settings**, each summed up in one line. **Time and memory** gives the detail of the estimate.

### Presets

Choose the base model first: the presets and their times follow it.

| Preset | What it sets | What to expect |
|---|---|---|
| Quick try | Two thirds of the recommended steps (600 for a Character of 17 images on MOSS-Image, 800 on FLUX.2 Klein 4B), Fast samples, no samples before training | A first look at whether the images work, with a weaker likeness. |
| Recommended | The options of the recipe, listed below, with the steps set for your images | The default. Measured for Character only, on MOSS-Image and FLUX.2 Klein 4B. |
| Trigger word only | Recommended, with the preservation on | What you trained appears far less without the trigger word. |

For Style, Object, Animal, Clothing, Place and Pose on MOSS-Image, Recommended already has the preservation on, so there is no separate Trigger word only card. Quick try keeps it off there. To train at full length without it, set **Preservation weight** to 0.

When you change an option, no preset is marked any more, except for the seed, the sample prompts and the images per prompt; choosing a card brings its options back. A run that starts from a LoRA keeps the rank, the alpha and the adapter of that LoRA with every preset.

### What the presets adapt to

- **What you train and the model.** Each recipe starts from its own number of steps, for a dataset of a given size. Some models have their own values:

  | | Steps | For | Learning rate |
  |---|---|---|---|
  | Character | 900 | 17 images | 0.0001 |
  | Character on FLUX.2 Klein 4B | 1200 | 17 images | 0.0001 |
  | Style | 1500 | 20 images | 0.0001 |
  | Style on SDXL | 900 | 20 images | 0.0001 |
  | Object | 1200 | 15 images | 0.0001 |
  | Animal | same as Character | 17 images | same as Character |
  | Clothing, Pose | same as Object | 15 images | same as Object |
  | Place | same as Style | 20 images | same as Style |
  | Style on Anima | 2100 | 20 images | 0.00002 |
  | Object on Anima | 2100 | 15 images | 0.00002 |

- **The number of images.** Only the images that are not excluded count. The steps follow the square root of their number, so four times the images give twice the steps, and are rounded to a multiple of 300 so that the last checkpoint comes at the usual interval. They never go above twice the number of the table, nor below what 10 images give. The presets follow when you add, remove or exclude images; the settings you changed yourself stay.

  | Images | 10 | 17 | 20 | 30 | 50 | 80 |
  |---|---|---|---|---|---|---|
  | Character | 600 | 900 | 900 | 1200 | 1500 | 1800 |
  | Character on FLUX.2 Klein 4B | 900 | 1200 | 1200 | 1500 | 2100 | 2400 |
  | Style | 1200 | 1500 | 1500 | 1800 | 2400 | 3000 |
  | Object | 900 | 1200 | 1500 | 1800 | 2100 | 2400 |

- **The rank.** The alpha follows the rank you type as long as the two are equal.
- **The graphics card.** It sets the memory settings and the times, never what the LoRA learns: the same dataset gets the same steps on every card.

- **Trigger word only.** It is on by default for Style, Object, Animal, Clothing, Place and Pose on MOSS-Image, and off for every other type and model, where it was not measured or stays your choice.

Only the Character steps for 17 images were measured. On MOSS-Image, an Animal was tried at 900 steps, Clothing and an Object at 1 200 with 15 images each, a Pose at 1 200 with 18, a Place and a Style at 1 500 with 20. The rest comes from what the makers of the models and of training tools advise, which differs widely from one to the other, and was not measured here.

### Time and memory

The summary adds the preparation of the images, the training and the samples. Each time comes from the first of these that exists:

1. **The last runs on this server**: the median of the last five that ended their training with the same model and memory settings, whoever launched them, brought back to the sizes and the kind of training you chose. Only durations are read. A run made with another graphics card is left out.
2. **Our tests**, when the server has the card they ran on, a GeForce RTX 4070 Ti.
3. **An estimate for another known card**: the time of our tests multiplied by the ratio of the two cards, once by their computing power and once by the bandwidth of their memory. The two results give the range shown. It was not checked on those cards.
4. **The time of our tests as it is**, for a card the page does not know, with a note that yours will differ.

For the A100, H100 and H200 cards, the computing power is taken from their bf16 figure, because their fp32 figure says little about training.

The times for a card of more than 16 GB come from runs that computed their blocks twice, so they do not count what the kept blocks save. See [Larger graphics cards](#larger-graphics-cards).

What was never timed is named and left out of the total: the preparation of the images before a first run, the training with memory settings fitted to a smaller card, and Trigger word only on FLUX.2 Klein 4B. The time of Fast samples is computed from that of Faithful ones by the number of steps, until a run here gives it.

The memory shown is what must be free when the run starts, against what is free now and what the card has.

### Trigger word only

- **Without it**, the class word alone, without the trigger word, also brings back what you trained.
- **With it**, after each image, the model with the LoRA is also held close to the base model on the same caption without the trigger word. What you trained then appears far less without the trigger word.

Measured with full runs of 1 800 steps with alpha 1 at 1024 pixels on a 12 GB card, on one person, with one run of each kind:

| | Without it | Trigger word only |
|---|---|---|
| Time of a step | 2.6 seconds | 5.9 seconds |
| Whole run, with fewer samples than the default | 1 h 23 | 3 h 11 |
| Likeness with the trigger word (higher is better) | 0.62 | 0.72 |
| Likeness without the trigger word (lower is better) | 0.62 | 0.25 |
| Likeness of other people (lower is better) | 0.41 | 0.20 |

On an Animal, one invented creature trained twice on MOSS-Image with the same 15 images, 900 steps and the default options, on a 12 GB card. The control images were judged by eye:

| | Without it | Trigger word only |
|---|---|---|
| Time of a step | 2.0 seconds | 4.5 seconds |
| Whole run | 49 min | 1 h 26 |
| Images with the trigger word that show the creature | 7 of 8 | 7 of 8 |
| Images without the trigger word that show it | 4 of 4 | 0 of 4 |
| Other animals that take some of its traits | 2 of 4 | 0 of 4 |

On Clothing, one outfit trained twice on MOSS-Image with the same 15 made-up images, each on another person, 1 200 steps and the default options, on the same card, judged by eye too:

| | Without it | Trigger word only |
|---|---|---|
| Time of a step | 2.0 seconds | 4.4 seconds |
| Whole run | 1 h 02 | 1 h 52 |
| Images with the trigger word that show the outfit | 8 of 8 | 8 of 8 |
| Images without the trigger word that show it | 4 of 4 | 0 of 4 |
| Other clothes that take some of its traits | 4 of 4 | 1 of 4 |
| People at the last step (0.21 before training, lower is better) | 0.38 | 0.32 |

On a Pose, one pose trained twice on MOSS-Image with the same 18 made-up images, 1 200 steps and the default options, on the same card, judged by eye too:

| | Without it | Trigger word only |
|---|---|---|
| Whole run | 1 h 04 | 1 h 52 |
| Images with the trigger word that show the pose | 7 of 8 | 8 of 8 |
| Images without the trigger word that show it | 3 of 4 | 0 of 4 |
| Other positions that take some of its traits | 4 of 4 | 0 of 4 |
| People at the last step (0.17 before training, lower is better) | 0.23 | 0.27 |

One sample of the last step reached 0.39 on the People measure with it, against 0.28 at most without it.

On a Place, one room trained twice on MOSS-Image with the same 20 made-up images, 1 500 steps and the default options, on the same card, judged by eye too:

| | Without it | Trigger word only |
|---|---|---|
| Time of a step | 1.9 seconds | 4.3 seconds |
| Whole run | 1 h 15 | 2 h 18 |
| Images with the trigger word that show the room | 5 of 8 | 7 of 8 |
| Images without the trigger word that show it | 4 of 4 | 0 of 4 |
| Other rooms that take three of its six traits or more | 4 of 4 | 0 of 4 |

With it, one other room still took the checkered floor, and the number of lamps was right on one image of eight only.

On a Style, one invented print style trained twice on MOSS-Image with the same 20 made-up images, 1 500 steps and the default options, on the same card, judged by eye too:

| | Without it | Trigger word only |
|---|---|---|
| Time of a step | 1.9 seconds | 4.4 seconds |
| Whole run | 1 h 15 | 2 h 17 |
| Images with the trigger word in the style | 8 of 8 | 8 of 8 |
| Those whose subject is the one asked for | 7 of 8 | 8 of 8 |
| Images without the trigger word in the style | 4 of 4 | 0 of 4 |
| Other techniques, such as a watercolor or a photo, that turn into the style | 4 of 4 | 0 of 4 |

On an Object, one invented teapot trained twice on MOSS-Image with the same 15 made-up images, 1 200 steps and the default options, on the same card, judged by eye too:

| | Without it | Trigger word only |
|---|---|---|
| Time of a step | 1.9 seconds | 4.5 seconds |
| Whole run | 1 h 03 | 1 h 53 |
| Images with the trigger word that show the object | 8 of 8 | 8 of 8 |
| Those that follow the setting or the action asked for | 4 of 8 | 4 of 8 |
| Images without the trigger word that show it | 4 of 4 | 0 of 4 |
| Other objects that turn into it | 4 of 4 | 0 of 4 |

With it, a pencil drawing of the object still came out as a photo.

This is why it is on by default for these six types on that model.

Trigger word only sets **Preservation weight** to 1 and **Preserve every** to 1; both stay adjustable under Quality. Every type but Character was measured with it on MOSS-Image only. For Character, it was not measured with the steps, the alpha of 16, the second training size and the caption dropout it uses by default.

### Start from

**Start from**, in the advanced settings of the **Training** tab, appears once a finished run of yours was trained on the chosen base model. It starts the new run from one of its checkpoints, step or merged, instead of the base model alone. The dataset can be the same one, changed or not, or another one.

The new run keeps the rank, the alpha and the adapter of that LoRA; they cannot be changed. Everything else is new: the optimizer, the order of the images, the seed, and the steps, which count from 1. The learning rate rises over the first 50 steps by default, because the optimizer knows nothing yet about a LoRA that already learned; this value was not measured. **Samples before training** then shows what the LoRA drew before the new steps.

The run works on its own copy of the LoRA, so the first run can be cleaned up afterwards. Another base model, even of the same family, is refused, and so is a LoRA that was not trained here. To train a run further on the same images with nothing else changed, use **Add steps** on its result: it goes on exactly from where the run stopped.

### All the options

| Option | Default | Range |
|---|---|---|
| Steps | from the recipe, the model and the number of images, see [What the presets adapt to](#what-the-presets-adapt-to) | 1 to 20 000 |
| Rank | 16 | 1 to 128 |
| Alpha | the same as the rank | above 0, at most 128 |
| Learning rate | 0.0001 (0.00002 on Anima with every type but Character and Animal) | 0.000001 to 0.01 |
| Scheduler | constant | constant, constant with warmup, cosine |
| Warmup steps | 0 | 0 to Steps |
| Resolution | 1024 | 512, 768 or 1024 pixels of side, as an area: images keep their shape. MiniMax H3-Image also takes 2048 |
| Also train at | 768 when Resolution is 1024, none otherwise | the other sides of the family |
| Caption dropout | 0.05 (0 on MiniMax H3-Image) | 0 to less than 1 |
| Upscale small images | off | on or off |
| Seed | drawn at random | 0 to 2 147 483 647 |
| Checkpoint every | 300 steps | 1 to Steps |
| Samples every | 300 steps | 0 (no samples) to Steps |
| Sample quality | Faithful, 50 steps | Faithful, 50 steps, Fast, 25 steps, and Turbo, 8 steps, when its speed LoRA file is on the server |
| Samples before training | on | on or off |
| Sample size | 1024 | 512, 768 or 1024 pixels of side, and 2048 with MiniMax H3-Image |
| Sample prompts | two prompts, a portrait and a full-body shot, with the trigger and class words | 1 to 4 prompts of one line of 500 characters at most |
| Images per prompt | 1 | 1 to 4. Each image of a prompt has its own seed, and its time adds up. |

The steps and the alpha of Character on MOSS-Image come from two full runs that differed only by alpha, 16 and 1, on one person with one seed. Likeness was scored every 300 steps on 8 images: with alpha 16 it passed the limit set before the test at step 600, and with alpha 1 at step 900. At step 900 with alpha 16, on the full set of test images, the scores were:

| | Alpha 16, 900 steps | Alpha 1, 1800 steps |
|---|---|---|
| Likeness with the trigger word (higher is better) | 0.64 | 0.62 |
| Likeness without the trigger word (lower is better) | 0.64 | 0.62 |
| Likeness of other people (lower is better) | 0.45 | 0.41 |

For a person that comes out too weak, raise Steps.

**Also train at** trains each image at each size ticked too, as one more image of the epoch, unless it lands on the same size as before. The number of steps stays the same: a step at 768 pixels takes about half the time of one at 1024. The cache holds the images at every size.

**Caption dropout** is the share of the steps trained without the caption, so 0.05 is 5 % of them.

Character uses both by default. They were measured together in two full runs that differed only by the seed, on the same person, against the run at 1024 pixels alone without caption dropout. All three runs did 900 steps with alpha 16:

| | 1024 alone | 1024 and 768, caption dropout 0.05: first seed | second seed |
|---|---|---|---|
| Average time of a step on a 12 GB card | 2.5 seconds | 1.9 seconds | 1.9 seconds |
| Likeness with the trigger word (higher is better) | 0.64 | 0.64 | 0.65 |
| Likeness without the trigger word (lower is better) | 0.64 | 0.64 | 0.64 |
| Likeness of other people (lower is better) | 0.45 | 0.44 | 0.43 |

Scores of runs that are nearly the same differ by about 0.04, so these runs show the same likeness in less time, not a better one. With the second size alone, without caption dropout, one run scored 0.62, 0.61 and 0.39.

On FLUX.2 Klein 4B, one run on one person was scored at four steps, on 16 images each, drawn in PotionUI with the distilled model. Without the LoRA the likeness was 0.17:

| | 900 steps | 1200 steps | 1500 steps | 1800 steps |
|---|---|---|---|---|
| Likeness with the trigger word | 0.52 | 0.57 | 0.55 | 0.57 |

The likeness no longer rose steadily after 1200 steps, so Character stops there on this model.

The training time that the **Training** tab shows is a time measured at 1024 pixels, scaled by the number of pixels of the sizes trained.

When you lower Steps under one of the periods or the warmup, that field is lowered to Steps with a note, unless you had set it lower yourself.

The seed fixes the images, flips, caption choices and noise drawn at each step. Two runs with the same seed and options draw the same, and their losses stay within a thousandth, but their LoRA files are not identical: the graphics card does not compute the training bit for bit the same twice.

Sample quality sets how many steps draw each sample image; the training is the same. Fast draws with half the steps of Faithful, with less detail. On a 12 GB card with the samples decoded on the graphics card, a Fast sample took about 74 seconds against 147 for Faithful; with the samples decoded on the processor, as the 12 GB preset does to keep the card under the peak of the training, Faithful takes about 163 seconds, and the Training tab adds the expected time of the samples to the training time. In that test the likeness scores of the Fast samples were lower on average and ranked the checkpoints differently, so choose the checkpoint to export on Faithful samples.

Turbo draws the samples in 8 steps without guidance, with a small speed LoRA made for the base model (HaDeS MOSS Turbo v2.0, Apache 2.0) added only while the samples are drawn: the training never sees it. In a full 1 800-step run on a 12 GB card, a Turbo sample took about 31 seconds with the image decoded on the processor (149 for Faithful), the samples took 7 minutes instead of 35, and the Turbo scores picked the same best checkpoint as Faithful, but the images differ from a full render (composition, clothes); draw the final choice with Faithful. The Training tab offers Turbo only when an administrator has added that file to the models of the server; the plugin finds it by its sha256. A second trial profile, Turbo sft, uses a 4-step speed LoRA made for the SFT model, offered the same way.

Sample size sets the side of each sample image, apart from the training resolution. In one measured run at 768 pixels, each image took about half the time of 1024 pixels, the average likeness score stayed close and the best checkpoint was the same; with two images per checkpoint, treat this as a hint. The Training tab shows the expected sample time only at the measured size.

Samples before training draws the sample prompts with the base model alone, before the first step, to compare with the trained checkpoints. Untick it to save one round of samples. The screens of a run and of its result name the sample quality the run used.

The optimizer is AdamW. The optimizer state is kept with the last checkpoint only, so that a stopped run resumes where it was.

### Speed

With the int8 base model, a run compiles the blocks of the model and computes the LoRA in the precision of the model (bf16), while the weights of the LoRA stay in float32. In a full run of 1 800 steps at 1024 pixels on a 12 GB card, a step took about 2.6 seconds instead of 5, the likeness score was 0.62 instead of 0.65, within the limit set before the test, and the card stayed below its earlier peak. That comparison was made on one person with one seed.

Compiling needs a C compiler and the Python headers beside the server, which the current Docker image of PotionUI installs. When one is missing, or when the compilation fails at the first step, the run says so in a warning and goes on without it: a step then takes about 4 seconds, and the training time shown before the launch is too short. The first step takes longer, up to about 30 seconds in our tests, and so can the first step at another image size, with the preservation, or the first Turbo sample.

A LoKr adapter is compiled too, but keeps its computation in float32. A run created before this version keeps its own settings when it resumes.

### Quality

These options are off by default, except the preservation for Style, Object, Animal, Clothing, Place and Pose on MOSS-Image. Anchor weight was measured on one character only, Preservation weight on one character, one style, one object, one creature, one outfit, one room and one pose, Weight averaging in one run on one person. Preservation at 1 on every step is what **Trigger word only** sets, see above; one step out of six at the same weight kept almost none of its effect. The anchor made the whole LoRA weaker. The others have not been measured on a real run yet. Change one at a time to compare runs.

| Option | Off at | Range | What it does |
|---|---|---|---|
| Anchor weight | 0 | 0 to 1000 | Adds to each step the weighted squared size of every change the LoRA makes to the model, to keep the changes small. Meant to make the person appear less in images without the trigger word. The Run events carry the size of the LoRA at each step. |
| Rank at high noise | 0 | 0 to Rank | On each step, keeps only this many ranks of every LoRA when the noise is full and every rank when there is no noise, in between in proportion. The samples and the exported LoRA use every rank. |
| Weight outside the face | 1 | 0 to 1 | Character only. The loss outside the box of the largest face found on each image takes this weight; inside the box it stays 1. The box follows the crop and the mirror. An image without a found face keeps the same weight everywhere. |
| Weight on the face | 1 | 0 to 1 | Clothing and Pose only. The loss inside the box of the largest face found on each image takes this weight; outside the box it stays 1. Meant to make the LoRA learn less of the people. |
| Preservation weight | 0 | 0 to 1000 | 1 by default for Style, Object, Animal, Clothing, Place and Pose on MOSS-Image. After each image, the output of the model with the LoRA on the caption without the trigger word is pulled toward the output of the base model on the same input. A step that does it takes about 2.3 times as long, and the captions without the trigger word are cached too. |
| Weight averaging | 0 | 0 to 0.9999 | Keeps a running average of the LoRA over the last steps, and writes it as the checkpoint, draws the samples with it and exports it. At 0.98 it covers about the last 50 steps. The training itself does not change: it goes on from its own weights, kept beside the last checkpoint so that a stopped run resumes exactly. In one Qwen-Image 2.1 run on one person, 0.98 changed the likeness by 0.01 over 24 pairs of images, within the margin of error. **Merged** then averages checkpoints that are already averaged. |
| Preserve every | 1 | 1 to 100 | Does the preservation on one step out of this many. The other steps take their usual time. Has no effect while the preservation weight is 0. |
| Adapter | LoRA | LoRA, LoKr | LoKr trains, on each layer, the Kronecker product of a small matrix and a low-rank one instead of two low-rank matrices, which gives a smaller file. Rank sets the rank of the low-rank side. Fused attention layers, such as the joint query, key and value layer of MOSS-Image, stay LoRA. PotionUI loads the mixed file as one LoRA. |

The face boxes are found when the dataset is frozen for a run, by the face detector of the server, and written with the captions of that version. A version frozen without a face detector, or before this version of the plugin, has no box: with Weight outside the face below 1, the run warns and trains as if it were 1. The dataset is frozen again with the boxes on the next run when faces are found.

## The states of a run

| State | Meaning |
|---|---|
| Waiting in the queue | Another run trains, one run trains at a time; or the run was launched for later and waits for its time. |
| Preparing | The engine starts and loads the models. |
| Preparing the images and captions | The images and captions are encoded once and kept in the training cache, which the next runs of the same images reuse. |
| Training | The steps run. |
| Paused for a generation | A generation took the graphics card; the run resumes by itself. |
| Interrupted | You stopped the run, the server stopped, a generation needed the graphics card, or the graphics card had too little free memory to start. The page says which. A run stopped by the server or by a generation goes back to its place in the queue by itself; one you stopped waits for **Resume** or **Finish here**. |
| Training finished | The run waits for you to choose a checkpoint: it did all its steps, or you ended it with **Finish here**. |
| Exporting | The chosen checkpoint is being written to the models of the server. |
| Done | Exported. Another checkpoint can still be exported until Clean up. |
| Failed | The engine stopped on an error. The page shows it; the engine log of the run has the detail. |
| Cancelled | You cancelled the run. |

**Start later**, next to **Launch**, keeps the run in the queue until a time you choose, until the graphics card has been free of generations for a number of minutes (up to 1 440), or both. Runs queued behind it that may start go first. The run page and the list say what it waits for.

**Stop** saves a checkpoint at the current step and ends the run as Interrupted. **Resume** continues from the last checkpoint and may change the learning rate. **Cancel** ends the run for good.

**Add steps**, in the Results tab, trains a finished run further, see below. While the added steps wait or run, **Cancel** gives up those steps only: the run goes back to Training finished with every checkpoint it has, and so does a run whose added steps fail.

**Finish here**, on an interrupted run that has a checkpoint, ends the training at its last checkpoint and opens its result, after asking to confirm. You choose, export and test among the checkpoints it has, like after a full run, but the run can no longer be resumed; **Add steps** trains it further. The checkpoint saved by **Stop** has no samples when the stop falls between two rounds of samples: **Draw samples** draws them.

### During the run

The screen of a run shows its stages with their progress and the time left, the step, the speed, the loss curve and the samples. While the run trains:

- **Draw samples now** draws the samples at the current step, with the prompts of the run or a prompt you write. A sample with your own prompt is kept but gets no likeness score.
- **Save a checkpoint now** writes a checkpoint at the current step.
- **Apply periods** changes how often checkpoints and samples are made.

The portrait shows the newest sample of a prompt, faded into from the one before, with a thumbnail for each step drawn and for those to come. Clicking a thumbnail shows that step, and **Replay** plays them in order. It only shows samples the run draws anyway, and it stops moving while the page is hidden.

**Likeness** follows the score of the samples, computed after each round on the processor of the server, like the one of the result but on the samples of the run only. Where the models that compute it are missing or set to run on the graphics card, nothing is computed during the training and the curve stays empty; the scores then come with the result. A Pose is not scored during the training. For an Object, an Animal or a piece of clothing, cutting the subjects out takes about 18 seconds an image on a processor with 4 cores and 4 GB of memory, so it is done during the training only when 8 GB of the memory of the server are free.

**Images learned** lights the image of the last step done and counts how many times each one was learned.

**Images that learn slowly** lists the images whose loss stays at 1.2 times the average or more, measured over at least 3 steps and compared at the same noise level. Such an image may be blurry, badly captioned or unlike the others.

## The result

When training ends, the Results tab lists one row per checkpoint with all its samples, and names the model the run was trained on, with the size of its file. The bar at the bottom names the picked checkpoint and holds the name of the file, **Export**, **Test** and **Clean up**. Above the rows, a card of likeness bars shows one bar per checkpoint, from the first step to the last and the merged one at the end: its height is the score and the light box with a line at its top and bottom is the margin of error. Clicking a bar or a row picks the checkpoint that Export and Test act on. For a Character run, the score compares the faces of the samples to the faces of the dataset; for a Style or Place run, it compares each whole sample image to the images of the dataset with the image embedder of the server; for an Object, Animal or Clothing run, it does so with the subject alone, cut out of its background and put on plain gray, so that a copied setting does not raise the score; for a Pose run, a language model gives it, see [The score of a pose](#the-score-of-a-pose). Either way each checkpoint gets a likeness score; the highest is marked **Highest score**, and the likeness bars show the score along the steps.

### A sample full screen

Clicking a sample opens it full screen, whole and uncropped: in the Results tab, on the screen of a run, portrait included, and for the image of **Test**. Beside it are the prompt, the score of that image where there is one, and the same sample at each checkpoint, with the one drawn before training at the end.

- **Left** and **right**, or a swipe, show the other samples of the checkpoint. **Up** and **down** show the same sample at the checkpoint above or below in the list; the zoom stays on the same spot, so what changes between two checkpoints stands out.
- A click on the image shows it at 100% of its pixels, or at twice the size on screen when it is already close to that; a second click shows it whole again. The mouse wheel, a pinch, **+** and **-** zoom up to 400%, and dragging moves the image.
- **Choose this checkpoint** picks it for Export and Test, in the Results tab only.
- **Esc**, the cross or a click beside the image closes the view.

The same sample means the same prompt and the same seed. An image added by **Refine** has no match at a checkpoint that was not refined, which then says **Not drawn**.

### The people of the dataset

A LoRA of a piece of clothing or of a pose can learn the people of its images too. For these two types, each row of the Results tab shows **People**: for each sample, the likeness of its largest face to the closest face of the dataset, then the mean over the samples that show a face. 1 would be the same face; two strangers are near 0. Compare it with the value before training, taken from the samples drawn at step 0: the closer to it, the better. A value well above it means that the LoRA draws the people of the dataset. Then add images of other people, or lower **Weight on the face**, see [Quality](#quality). The measure needs the face models of the server, and does not change the score.

### The score of a pose

No model of the server compares two poses, so the language model that writes the captions gives a provisional score. For each sample, it is shown up to three images of the dataset and the sample, and is asked if the last one shows the same pose or action, yes or no. The score is the share of yes, and its margin is wide with few samples: **Refine** narrows it. The model can be wrong, above all on hands and on left and right, so look at the samples before you choose. The answers are kept, so each sample is asked about once. If the model stops, the answers already given stay, and opening the result again goes on. Without a language model that sees images, there is no score and the Results tab says so.

### The background removal model

The score of an Object, Animal or Clothing run and the check of the size of the subject need a background removal model, BiRefNet, in the `detection_segm` folder of the models of the server. The Remove background tool of PotionUI uses the same file and offers to download it. LoRA Trainer never downloads it.

The model keeps what stands out most in the image. On 65 public photos with one animal each, it kept the animal on 26 of the 27 where the animal filled more than 15 % of the frame. Where the animal filled less than 5 %, it took a larger thing beside it, such as a car or a sofa, on 10 photos of 17; the other 7 got the warning about a small subject. So crop the images around the subject. For Clothing, the model keeps the person with the garment: the score then says how close the dressed person looks, not the garment alone. In the trial of one outfit it gave 0.86 to another folk dress with none of its traits, and 0.80 to an image that shows them all: judge a garment by eye.

Without it, the Check says that subjects were not looked at, and the score compares whole images, which the Results tab says beside the score. A run keeps the way its first score was made, so its scores stay comparable: the runs already scored before this version stay on whole images, and a run scored on subjects cut out waits for the model if the file is removed. The subjects cut out are kept, so each image is computed once. The graphics card does the work when it is free, the processor otherwise: the first Check of 15 images then takes about 5 minutes on 4 cores.

Each score comes with a margin of error, shown as `± 0.06` and as a light band on its bar: two rows whose bands overlap cannot be told apart. With the 2 samples of a run the margin comes from a measured spread of the score between images; from 5 images on, it comes from the images of that checkpoint. **Refine +8**, on a row, draws 8 more images of that checkpoint, with the prompts of the run and new seeds, and scores them: the score becomes the mean of all its images and the margin narrows. Refine it again for 8 more. It uses the graphics card like **Draw samples** below, and needs the checkpoint to have samples first. When the run has two checkpoints or more, a **Merged** row averages the last three, with equal weights. It can be exported like the others.

To merge other checkpoints, tick **select** on two steps or more and click **Merge N steps**: a new **Merged** row averages them with equal weights. The same choice twice gives the same row. A merged checkpoint cannot be merged again, and a deleted step can no longer be selected. A merge is possible until the run is cleaned up, also after an export.

A merged checkpoint starts with no samples and no score. **Draw samples**, on any checkpoint without samples, draws them with the prompts and seeds of the run, then scores it like the steps. Drawing uses the graphics card: it is refused while a training run waits or runs, while a generation holds the card, or with less than about 9 500 MiB free. One checkpoint is drawn at a time. A generation that starts on the same card stops the drawing, which then says so; click **Draw samples** again once the card is free.

### Film

**Film**, at the top of a result, makes a short video from the samples the run already has, one prompt at a time: each step fades into the next, with its number, and the last one stays longer. It lasts 24 seconds at most. No image is drawn for it, and it is made on the processor the first time you ask, then kept with the run. It needs the samples of at least two steps, and the video encoder that PotionUI uses for its own videos.

### Export

Pick a checkpoint, give a name of 1 to 64 letters, digits, dashes or underscores, and click **Export**. The file `<name>-<family>-v1.safetensors` (such as `moss_image` or `flux2_klein`) is written to the LoRA folder of the server's models (`v2`, `v3`... when the name is taken), added to the models with your trigger word, and available at once in the LoRA list of a generation. Its metadata holds the rank, the alpha, the trigger word (also under `modelspec.trigger_phrase`) and the base model it was trained on; the other training settings stay in the run.

After an export, any checkpoint whose file is still there, the merged one included, can be exported under its own name. The run then points at the last exported file, and the earlier files stay in the models. A failed export leaves the run on its previous export.

**Test** starts a generation with the last exported LoRA at strength 1.0 through the preset of its family, such as MOSS-Image or Flux2, with the prompt `<trigger> <class>, portrait, natural light`. It needs that preset to be available to you. A LoRA of FLUX.2 Klein 4B is tested in 8 steps on the distilled model, `flux-2-klein-4b.safetensors`, which the Flux2 preset is made for; without that file on the server, the test is refused and says so. When the picked checkpoint is not the exported one, the button reads **Export and test**: it exports that checkpoint under the name you typed, then tests it. The page follows the generation and shows its image above the checkpoints when it has finished; click the image to open it full size. It is also in your History. **Test** again after a finished test starts a new generation; a new export starts a new test too.

### Add steps

**Add steps**, at the top of a result, queues a finished run again for the number of steps you give, on the same images and options. It goes on from its last step checkpoint with the state of the optimizer, so the result is the one the run would have had with more steps from the start, within the small differences between two runs with the same seed. The screen shows the last step, the new one and the time at the speed the run had. The disk space, the quotas and the server are checked again first. The checkpoints, their scores and the exported file stay; the new last three checkpoints get a merge of their own.

It is not offered when the training state was removed by **Clean up** or with the last step checkpoint, when the learning rate followed the cosine schedule, which ends at zero, or when the run has used all the training time the server allows for one run.

### Delete a checkpoint

**Delete**, on a row of the Results tab, deletes the files of that checkpoint: its LoRA and, on the last step, the state of the optimizer. To delete several steps at once, tick **select** on two or more and click **Delete N steps**. The page asks to confirm with how much it frees, and a deletion cannot be undone.

- The row stays, marked **Deleted**, with its samples and its score. It can no longer be exported, merged, refined or chosen in **Start from**.
- Deleting the last step ends **Add steps** for this run, because the training goes on from that step.
- A file you exported is a copy among the models of the server, so it stays when you delete its checkpoint. That checkpoint can no longer be exported under another name.
- A **Merged** checkpoint has its own file: it stays when you delete the steps it averages. Once deleted, it is not made again by itself; merging the same steps again brings it back in its row.
- It is possible once the training is finished, before or after an export, and not while samples are being drawn for the run.

### Clean up

**Clean up** deletes every checkpoint but the last exported one, the optimizer state, the text and image caches of the run and its copy of the LoRA it started from, and asks to confirm with how much it frees. The samples, the journal and the exported file stay. A run that failed or was cancelled can be cleaned up too. After Clean up, the removed checkpoints are marked **Deleted** in the list and can no longer be exported.

## Assistant and MCP

Five tools let the assistant of PotionUI, and MCP clients with a key of the user, look at your training and start a run. They see what you see on the page: your own datasets and runs, every one for an administrator.

| Tool | What it returns |
|---|---|
| `lora_trainer_datasets` | Your datasets: id, name, recipe, trigger word, class word. |
| `lora_trainer_runs` | Your runs, newest first: state, step out of the total, place in the queue, model family, dataset. |
| `lora_trainer_run` | One run by id: state, step, error if any, and its checkpoints with their identity score. |
| `lora_trainer_plan` | Runs the Check of a new run without starting it, from a dataset, the model ids of the base model files and optional run options. When the run can start, also returns a launch token, valid 10 minutes. |
| `lora_trainer_start` | Starts the run a launch token stands for. The Check runs again first. A token works once, and only for the user who asked for it. In the assistant, you approve the start before it happens. |

No tool stops, exports or deletes anything. Launch tokens live in the server's memory: a restart forgets them.

## Files on the server

Datasets, runs and the training cache are kept in the storage folder of LoRA Trainer, in the storage of PotionUI. A run writes up to about 3 GB with the default options: checkpoints, the optimizer state, samples and caches. The exported LoRA goes to the models of the server and counts like any other model.

## Larger graphics cards

During a step, a 12 GB card forgets the intermediate results of each block and computes them again on the way back. A card of more than 16 GB keeps them for as many blocks as fit, which saves up to a third of the step. The images, the noise and the arithmetic stay the same, so the LoRA learns the same thing and nothing else changes: one image at a time, the same steps, rank and learning rate.

The plugin fills at most 90 % of the card. The table is computed for training at 1024 pixels, from the real size of each model and of its intermediate results. **It was not measured on any of these cards.** A cell gives the blocks kept, then what must be free when the run starts.

| Base model | 24 GB | 32 GB | 48 GB | 80 GB | 96 GB |
|---|---|---|---|---|---|
| SDXL fp16 (70 blocks) | 70, 18 GB | 70, 18 GB | 70, 18 GB | 70, 18 GB | 70, 18 GB |
| Anima bf16 (28) | 28, 19 GB | 28, 19 GB | 28, 19 GB | 28, 19 GB | 28, 19 GB |
| FLUX.2 Klein 4B bf16 (25) | 14, 20 GB | 25, 27 GB | 25, 27 GB | 25, 27 GB | 25, 27 GB |
| FLUX 3 Image Klein int8 (38) | 12, 20 GB | 20, 27 GB | 36, 41 GB | 38, 43 GB | 38, 43 GB |
| MOSS-Image int8 (42) | 9, 20 GB | 15, 27 GB | 28, 42 GB | 42, 58 GB | 42, 58 GB |
| MOSS-Image bf16 (42) | 6, 20 GB | 14, 27 GB | 29, 41 GB | 42, 53 GB | 42, 53 GB |
| Z-Image int8 (34) | 7, 19 GB | 12, 26 GB | 23, 41 GB | 34, 56 GB | 34, 56 GB |
| Qwen-Image 2.1 int8 (32) | 7, 20 GB | 12, 27 GB | 23, 41 GB | 32, 53 GB | 32, 53 GB |
| Qwen-Image 2.1 bf16 (32) | 3, 21 GB | 10, 26 GB | 27, 42 GB | 32, 46 GB | 32, 46 GB |
| Ideogram 4.6 int8 (34) | 3, 20 GB | 7, 27 GB | 15, 41 GB | 31, 69 GB | 34, 74 GB |
| Krea 2 int8 (28) | 0, 19 GB | 4, 27 GB | 10, 40 GB | 24, 70 GB | 28, 78 GB |
| MiniMax H3-Image int8 (50) | 5 in the memory of the server, 22 GB | 3, 27 GB | 14, 41 GB | 37, 70 GB | 48, 84 GB |

- **Samples** are decoded on the card when 4 GB are left beside the model, otherwise on the processor.
- **Compilation** is on for every model that fits whole on a card of more than 16 GB. Qwen-Image 2.1, Ideogram 4.6, Krea 2 and MiniMax H3-Image were never compiled on a graphics card, only as miniature models on a processor. If the compiler fails at the first step, the run goes on without it.
- **Captions** are written on the card when 20 480 MiB are free, enough for the largest text encoder. MOSS-Image and FLUX.2 Klein 4B keep their measured limit of 9 200 MiB.
- **When the card runs out of memory during a step**, the run writes a warning, redoes that step without keeping any block, and goes on that way to its end. This can happen with a LoKr adapter, which computes in fp32 and needs about half as much again for each block.
- An int8 model needs more memory for each kept block than its size suggests, because its weights are kept a second time in bf16.

## Limits

### What was never tried

The page does not repeat these. Nothing here is known to fail; nobody has measured it in this plugin yet.

- Any type but Character on another model than MOSS-Image.
- More than one person on Anima, Z-Image, FLUX 3 Image Klein, SDXL, Qwen-Image 2.1 and Ideogram 4.6.
- Another learning rate than the default on these six models, Krea 2 and MiniMax H3-Image.
- Captions as tags with Anima.
- The steps set for the number of your images, except at the number each type was tried with: see [What the presets adapt to](#what-the-presets-adapt-to).
- The option **Weight on the face** and the **LoKr** adapter, and the effect of **Start from** on quality.
- The memory settings of cards under 12 GB or over 16 GB, and those of MOSS-Image from its bf16 base model: they are computed.

### What was measured


- Every type but Character was tried on MOSS-Image only, on one invented subject each: a style, an object, a creature, an outfit, a room and a pose. The score of a place does not tell a room from another that took its traits. Style and Object follow common practice, Animal takes the settings of Character, Clothing and Pose those of Object, Place those of Style. The thresholds of the Same person and Images that look alike warnings were set on small public photos, close portraits for the first; a small or turned face can be missed. The score of a Style or a Place says how close a sample looks to the dataset, content included: in the Style trial without Trigger word only, images in the style scored 0.86 with its trigger word and 0.85 when another technique was asked for. The score of an Object or an Animal says how close the subject looks, and was not checked against the eye yet: it can miss a small detail, such as a marking or a logo.
- **Weight outside the face** at 0.1 and **Rank at high noise** at 8 were each tried once on MOSS-Image, on one invented person, against the same run without the option, at step 900 with 16 prompts. Neither reached the gain set beforehand as worth having: the variety of the images rose by 0.012 with the first, for 0.030 asked, and the likeness by 0.028 with the second, trained on 5 images, for 0.04 asked. Neither cost time or memory. Both stay off by default.
- Two model families were measured on whole runs: MOSS-Image from its int8 base model, and FLUX.2 Klein 4B from its bf16 Base model. The bf16 base model of MOSS-Image takes about 5 GB more than the int8 one; its memory settings are computed from the size of the file, not measured.
- Eight more families were trained on one 12 GB card, in short runs: 200 steps at 512 pixels then 50 at 1024, on one person. Krea 2 had one run of 900 steps at 1024 and 768 pixels instead, on one person: its likeness was 0.15 before training, then 0.57, 0.63 and 0.61 at steps 300, 600 and 900, and the small features of the person were on every image at step 900 only. The table gives what was measured at 1024 pixels. The seven others then had one longer run each on the same person, see the likeness table under it. No other learning rate was tried. Choose the Base file of a model, not a Turbo or distilled one: the plugin cannot always tell them apart.

  | Family | Base model file | Blocks in the memory of the server | Memory taken on the card | Seconds a step | Seconds a sample, Faithful / Fast |
  |---|---|---|---|---|---|
  | SDXL | fp16 | none | 7 100 MiB | 0.5 | 26 / 23 |
  | Anima | bf16 | none | 5 800 MiB | 1.0 | 40 / 32 |
  | FLUX 3 Image Klein | int8 | none | 8 100 MiB | 2.1 | 92 / 54 |
  | Z-Image | int8 | none | 9 200 MiB | 2.9 | 73 |
  | Qwen-Image 2.1 | bf16 | 20 of 32 | 9 400 MiB | 4.7 | 91 / 62 |
  | MiniMax H3-Image | int8 | 40 of 50 | 9 000 MiB | 4.7 | 23 |
  | Ideogram 4.6 | int8 | 14 of 34 | 10 500 MiB | 5.1 | 40 |
  | Krea 2 | int8 | 19 of 28 | 10 200 MiB | 8.1 | 272 / not timed |
- Likeness by training step, with the default settings of a Character run: one run and one person for each family, four samples at each step, drawn with Fast where the family has it. All seven were trained on prose captions, Anima and Ideogram 4.6 included, so tags were not measured. The score compares the faces with the images of the dataset, and four samples leave a wide margin, so read the shape of a row and not the gap between two families.

  | Family | Before | 300 | 600 | 900 | 1200 | What the samples show |
  |---|---|---|---|---|---|---|
  | SDXL | 0.20 | 0.57 | 0.59 | 0.58 | 0.61 | The face looks harder and older than the person from step 300 |
  | Anima | 0.01 | 0.61 | 0.67 | 0.66 | 0.70 | Strong colours at times |
  | FLUX 3 Image Klein | 0.15 | 0.44 | 0.62 | 0.65 | 0.67 | |
  | Z-Image | 0.13 | 0.38 | 0.61 | 0.63 | 0.62 | Drawn in 15 steps, several samples were blurred |
  | Qwen-Image 2.1 | 0.17 | 0.53 | 0.66 | 0.68 | not played | |
  | MiniMax H3-Image | 0.26 | 0.45 | 0.56 | 0.60 | 0.58 | |
  | Ideogram 4.6, old noise setting | 0.28 | 0.36 | 0.49 | 0.56 | 0.60 | The hair stays brown where the person has red hair, at step 1200 too |
- Ideogram 4.6 was trained with a noise setting of the wrong sign in all these runs: half of its steps were under a noise level of 0.27, against 0.73 now, while the colours of an image are set at high noise. A second run of 900 steps with JSON captions had the same fault, scored 0.60 on the same prompts and kept the brown hair. The setting is corrected since 0.4.0: the same run then scored 0.46, 0.57 and 0.68 at steps 300, 600 and 900, with red hair on all eight images.
- Qwen-Image 2.1 samples and its load test are drawn at CFG 1, without guidance, as its authors advise. On the same LoRA, prompts and seeds, eight images of one person scored 0.71 at CFG 1 and 0.69 at CFG 4, a gap too small to call better, with no faulty image on either side, in 91 seconds an image instead of 152. In 20 steps at CFG 1 they scored 0.71 in 62 seconds. Hands were not visible, so they were not judged. The samples of the likeness table above were drawn at CFG 4.
- Z-Image has no Fast samples: with the same LoRA, two samples drawn in 15 and in 20 steps were blurred, and sharp in 30.
- MiniMax H3-Image is a distilled model that draws in 6 steps. Its training needs the file `minimax_h3_image_training_adapter_v1.safetensors` among the LoRAs of the server; the plugin recognises it by its content, whatever its name. It is used during the training steps only: the samples are drawn without it and the exported LoRA does not contain it. On a 12 GB card nearly the whole model waits in the memory of the server, which needs about 64 GB, and each step is slower for it. Its text encoder also goes through the card block by block.
- MiniMax H3-Image can also train and draw its samples at 2048 pixels, the size it is made for. It reads an image in squares of 32 pixels, so at 1024 pixels it sees a quarter of the detail it sees at 2048. **One run of 900 steps on one person did not show a better likeness**, so 1024 stays the default. With that LoRA, four full-body images drawn at 2048 pixels had better formed faces than four drawn at 1024, with a likeness of 0.24 against 0.16: still far from the person. Four things to know before choosing it:
  - Only images of about 2048 x 2048 pixels or more train at that size. Smaller ones train at their own size, and the Check lists them.
  - If you change Resolution to 2048, untick 768 under **Also train at**: otherwise half of the steps stay at the small size.
  - On a 12 GB card, 48 of the 50 blocks waited in the memory of the server. The run took 9 700 MiB of the card at most, desktop included, and 64 GB of memory. For other cards the memory is computed: on 24 GB about 14 blocks wait.
  - A step took 12.8 seconds on average, and a sample drawn at 2048 pixels 76 seconds instead of 25. The time shown before the first run counts four times the pixels of 1024, so it is too long.
- On a card with less memory than a base model was measured on, the run keeps as many blocks of the model as needed in the memory of the server and brings each one to the card when a step reaches it. Blocks are then not compiled. The need shown for such a run is an estimate. A time is given for it only with the card and the base model file of the table above; otherwise it appears once a run has ended with these settings on the server.
- FLUX.2 Klein 4B was measured with one Character run of 1800 steps at 1024 and 768 pixels, on one person: about 9 800 MiB of the card on top of what it already used, 1.4 seconds a step on average, 43 seconds a Fast sample and 68 a Faithful one. Trigger word only, Style, Object and LoKr were not tried with it, so the Training tab gives no time for Trigger word only. Some samples drawn during the run show a band of 6 to 8 pixels at the right edge; the images made with the LoRA in PotionUI do not.
- Played on a server in Docker on Windows with a 12 GB graphics card. Linux without Docker and macOS were not tried; macOS has no graphics card that training can use. On Windows without Docker, the plugin turns on and its engine launcher was tested, but no training was played; there, a process started by the engine that survives a forced stop is stopped again at the next stop of the same run, but one left by an engine that ended by itself can stay behind.
- With MOSS-Image and FLUX.2 Klein 4B, the text encoder writes the captions on the graphics card when at least 9 200 MiB of it are free as the captions start (20 480 MiB for every other family, and only on a card of more than 16 GB), in under a second a caption, and lets the card go before the model loads; otherwise it runs on the processor, at about 25 seconds a caption. Either way it runs only the first time: then the training cache serves the captions.
- The exported LoRA has no base model tag: the app warns at each generation that uses it until you set its base model by hand in the model library. The export panel says so.
- **Test** proves that a generation with the LoRA finished, not that every key of the file was applied: the count of applied and rejected keys is written only to the log of the server.
- The engine reads commands between two steps and between two captions, and reads Stop and the graphics card requests of a generation at every denoising step of a sample. A generation that starts while samples are being drawn waits a few seconds: the run saves a checkpoint at its current step and resumes from it once the server is free. The samples of that step can stay incomplete; **Refine +8** draws more on the Result screen.
- With **Protected run**, the generation request stays open until the run ends. In our test a generation waited about 3 minutes, then went through; longer waits were not tried.
- Writing captions and drawing the samples of a checkpoint are followed in the memory of the server: a restart of the server forgets them. Start them again.
- The training cache grows with each new dataset and has no size limit of its own; an admin empties it with **Clear cache**.
- A restart of the server container during a run was played on a real run: the run resumed on its own from its last checkpoint and redid the steps after it. Re-creating the container during a run was not played.
- Samples of MOSS-Image take about 163 seconds each on a 12 GB card with the Faithful quality, about 75 seconds with Fast and about 31 seconds with Turbo; fewer samples make a run shorter.
