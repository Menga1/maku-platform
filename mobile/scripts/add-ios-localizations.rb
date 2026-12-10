# Adds MAKU's translated permission prompts (InfoPlist.strings) to the
# generated iOS project, so the system pop-ups (location, camera, photos)
# appear in the same language as the app. Declaring these localizations also
# makes iOS report the device language to the web view, which MAKU uses to
# pick its interface language. Apple rejected 1.0.0 (7) under guideline 4
# because the prompts were English while the app showed French.
#
# Run after `npm run add:ios`:  bundle exec ruby scripts/add-ios-localizations.rb
# Idempotent: re-running changes nothing.
require "fileutils"
require "xcodeproj"

SRC = File.expand_path("../native/ios", __dir__)
APP_DIR = "ios/App/App"
PROJECT = "ios/App/App.xcodeproj"

langs = Dir.children(SRC).select { |d| d.end_with?(".lproj") }.map { |d| d.delete_suffix(".lproj") }.sort
abort "no localizations in #{SRC}" if langs.empty?

langs.each do |lang|
  FileUtils.mkdir_p(File.join(APP_DIR, "#{lang}.lproj"))
  FileUtils.cp(File.join(SRC, "#{lang}.lproj", "InfoPlist.strings"),
               File.join(APP_DIR, "#{lang}.lproj", "InfoPlist.strings"))
end

project = Xcodeproj::Project.open(PROJECT)
target = project.targets.find { |t| t.name == "App" } or abort "App target not found"
group = project.main_group["App"] or abort "App group not found"

variant = group.children.find { |c| c.isa == "PBXVariantGroup" && c.name == "InfoPlist.strings" }
unless variant
  variant = project.new(Xcodeproj::Project::Object::PBXVariantGroup)
  variant.name = "InfoPlist.strings"
  variant.source_tree = "<group>"
  group.children << variant
end

langs.each do |lang|
  next if variant.children.any? { |f| f.name == lang }
  ref = project.new(Xcodeproj::Project::Object::PBXFileReference)
  ref.name = lang
  ref.path = "#{lang}.lproj/InfoPlist.strings"
  ref.source_tree = "<group>"
  ref.last_known_file_type = "text.plist.strings"
  variant.children << ref
end

unless target.resources_build_phase.files_references.include?(variant)
  target.resources_build_phase.add_file_reference(variant, true)
end

regions = project.root_object.known_regions
(langs + ["Base"]).each { |l| regions << l unless regions.include?(l) }
project.save
puts "  ✓ InfoPlist.strings localizations: #{langs.join(', ')}"
