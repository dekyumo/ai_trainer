# Goal

The goal of this project is as follows:

 make an AI agent harness in python
 this AI agent harness makes:
 - a curriculum for learning AI
 - an AI chat site with Pi (the AI web framework) that lets you experiment with AI with some fake data

An example is given in example_course_item.md. This example teaches the basics of AI to a Thai and English language speaking food science and business major, who had working experience in a flour mill.

# Predicted code items

- an agent harness that prepares a curriculum:
   * web search and youtube search to find some appropriate youtube videos, books, pages, stack overflow or stack overflow style posts on the subject. This is not deep research, this is being able to offer reference material in the learner's mother tongue, as well as a list of concepts that has to be learnt
   * curriculum making agentic framework that sets the learning objectives (in terms of concepts, doable capabilities after training, etc...)
   * curriculum to materials: implement the curriculum as a list of md files with attached assets
   * curriculum to website: copy the default website, add some simple tools (for example, if we want to train someone who worked in a flour mill, make a tool that retrieves fake milling sensor data, and make up some contracts with imaginary clients that need to be inspected, if it's for someone in HR, make a fake dataset with personel data, some fake employment contracts, etc...), and some agents (a memory agent, a planner agent, an overlord agent to launch sub agents, and some writer agents)
   * renderer: renders the md file to pdf with preferably very pleasant and legible presentation

- a simple agent harness that can be copy pasted for the above

The final result is a bunch of PDFs that contain multimedia courseware with links to appropriate videos, posts, stack overflow, twitter messages, models on huggingface, etc...
And a tested website that is a playground to play with AI while studying for the course.

 